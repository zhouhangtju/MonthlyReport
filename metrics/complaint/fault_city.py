"""EOMS 投诉工单实际故障地市核验。"""
import re

from metrics.installation.common import text

CITIES = ('杭州', '嘉兴', '宁波', '温州', '金华', '绍兴', '湖州', '台州', '衢州', '丽水', '舟山')
LOCATION = re.compile(r'【故障地点[：:]?】\s*[：:]?\s*([^【]*)')
ADDRESS_CITY = re.compile(r'^(?:浙江省)?@?(' + '|'.join(CITIES) + r')市')
ENDPOINT = re.compile(r'([AZ])端[：:]?', re.I)


FAULT_ADDRESS = re.compile(r'(?:实际)?故障(?:地址|地点)[】]?\s*(?:[:：]|为|在)\s*([^【\n，。；;]+)')


def cross_city_evidence(source, row, parts):
    """地址优先，缺少地址时仅在责任地市和现场班组区县共同指向一端时推断。"""
    ends = {row['a_city'], row['z_city']}
    addresses = {}
    for field in ('结单意见', '附加报结信息', '附加说明', '处理备注', '投诉内容'):
        for value in FAULT_ADDRESS.findall(text(source.get(field))):
            value = ''.join(value.split())
            sides = ENDPOINT.findall(value)
            if len(sides) > 1:
                continue
            match = ADDRESS_CITY.match(ENDPOINT.sub('', value))
            if match:
                addresses[match[1]] = field
            if sides and value.upper().startswith(sides[0].upper() + '端'):
                addresses[row[sides[0].lower() + '_city']] = field
    if addresses:
        if len(addresses) == 1 and set(addresses) <= ends:
            city, field = next(iter(addresses.items()))
            return city, field + '明确故障地址', False
        return None, '故障地址冲突或不在两端，保留所属地市', True
    team = text(source.get('当前责任班组'))
    last = text(source.get('最后处理班组'))
    cities = {c for c in CITIES if c in team}
    hits = set()
    for side, segment in zip(parts[1::2], parts[2::2]):
        area = re.match(r'^(?:浙江省)?@?(..市)@([^@]+)[区县市]@', segment)
        if area and len(area[2]) >= 2 and last.startswith(area[2]):
            hits.add(row[side.lower() + '_city'])
    if len(hits) == 1 and hits == cities:
        return next(iter(hits)), '责任班组地市与最后处理班组区县共同指向该端，待复核', True
    return None, '故障地址未明确，保留所属地市', True


def resolve_fault_city(row, source, reviews):
    locations = LOCATION.findall(text(source.get('投诉内容')))
    if not locations:
        return
    address = ''.join(locations[0].split())
    row['fault_location'] = locations[0].strip()
    parts = ENDPOINT.split(address)
    if len(parts) == 1 and len(locations) == 1:
        match = ADDRESS_CITY.match(address)
        if match and len(set(re.findall('(' + '|'.join(CITIES) + ')市', address))) == 1:
            if match[1] != row['city']:
                row.update(city=match[1], city_status='故障地点明确指定地市')
        return
    for side, segment in zip(parts[1::2], parts[2::2]):
        match = ADDRESS_CITY.match(segment)
        if match:
            row[side.lower() + '_city'] = match[1]
    ends = {row['a_city'], row['z_city']}
    if len(locations) == 1 and len(parts) == 5 and None not in ends and len(ends) == 1:
        if row['city'] not in ends:
            row.update(city=row['a_city'], city_status='两端同市')
        return
    row['city_review'] = True
    row['city_status'] = '故障地点有歧义，保留所属地市'
    if row['order_id'] in reviews:
        target = reviews.pop(row['order_id'])
        if len(locations) != 1 or len(parts) != 5 or target not in ends or target not in CITIES:
            raise ValueError(f"复核地市与工单两端不符：{row['order_id']}")
        row.update(city=target, city_review=False, city_status='按指定地市复核')
    elif len(locations) == 1 and len(parts) == 5 and None not in ends:
        target, reason, pending = cross_city_evidence(source, row, parts)
        row.update(city=target or row['city'], city_review=pending, city_status=reason)
