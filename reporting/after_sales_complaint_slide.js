const fs = require('fs');
const path = require('path');

function addAfterSalesComplaintSlide(pptx, data, month, background) {
  const slide = pptx.addSlide();
  if (background) background(slide);
  const font = 'Microsoft YaHei', blue = '4F81BD', red = 'C0504D', ink = '174989';
  const text = (value, x, y, w, h, fontSize, extra = {}) => slide.addText(value, {
    x, y, w, h, fontFace: font, fontSize, color: ink, margin: 0, valign: 'mid',
    paraSpaceAfter: 0, paraSpaceBefore: 0, ...extra,
  });
  text('售后投诉处理情况', .16, .025, 10, .61, 25, {objectName:'Title', color:'FFFFFF', bold:true});
  if (!data) {
    text(month + ' 暂无售后投诉处理结果', .3, 1, 12, .5, 16);
    return slide;
  }
  const heading = (value, y) => text(value, .12, y, 13, .27, 14.5, {bold:true, objectName:'Panel heading'});
  const summary = (value, y) => text(value, .36, y, 12.85, .32, 12, {fit:'shrink'});
  const chart = (title, x, y, w, h, series, colors, extra = {}) => {
    const bottom = y > 4;
    const values = series.flatMap(s => s.values).filter(Number.isFinite);
    if (!values.length) {
      text(title + '（暂无数据）', x, y, w, .4, 10, {align:'center'});
      return;
    }
    slide.addChart(pptx.ChartType.bar, series, {
      x, y, w, h, objectName:title, barDir:'col', barGrouping:'clustered',
      showTitle:true, title, titleFontFace:font, titleFontSize:bottom ? 10.5 : 12,
      titleColor:'595959', titleBold:true, chartColors:colors,
      showLegend:series.length > 1, legendPos:'t', legendFontFace:font, legendFontSize:9, legendColor:'595959',
      catAxisLabelFontFace:font, catAxisLabelFontSize:bottom ? 8.5 : 9.5, catAxisLabelColor:'595959',
      catAxisLineColor:'D9D9D9', catAxisLineSize:.5, catAxisMajorTickMark:'none', catAxisMinorTickMark:'none',
      valAxisLabelPos:'none', valAxisLineShow:false, valAxisMajorTickMark:'none', valAxisMinorTickMark:'none',
      valGridLine:{style:'none'}, valAxisMinVal:0, valAxisMaxVal:Math.max(1,...values)*(bottom ? 1.14 : 1.15),
      showValue:true, dataLabelPosition:'outEnd', dataLabelFormatCode:'0.0', dataLabelColor:ink,
      dataLabelFontFace:font,
      dataLabelFontSize:bottom ? 8.5 : 9.5,
      showCatName:false, showCatNameOnLabel:false, showShadow:false,
      barGapWidthPct:200, ...extra,
    });
  };
  const province = data.province;
  const sla = province.complaint_count && province.sla_evaluated_count === province.complaint_count &&
    province.sla_exceeded_count === 0 ? '各保障等级专线均达到SLA处理时限要求。' : data.sla_narrative;
  heading('1. 投诉工单处理时长分析', .76);
  summary(data.narrative + sla, 1.05);
  const duration = data.city_ranking;
  chart('各地市投诉处理时长（小时）', .36, 1.61, 6.27, 2.49, [
    {name:'平均处理时长', labels:duration.map(r=>r.city), values:duration.map(r=>r.average_hours)}
  ], [blue]);
  const levels = data.levels.map(r=>r.level);
  chart('投诉处理时长分析（小时）', 6.77, 1.61, 6.27, 2.49, [
    {name:'标准处理时长', labels:levels, values:data.levels.map(r=>r.standard_hours)},
    {name:'实际处理时长', labels:levels, values:data.levels.map(r=>r.average_hours)}
  ], [blue,red], {barGapWidthPct:220, barOverlapPct:-25});
  heading('2. 投诉工单处理原因分析', 4.18);
  const ratio = data.complaint_ratio || {};
  const current = ratio.province?.complaints_per_10000;
  const top = [...data.cities].filter(r=>r.complaint_count>0).sort((a,b)=>b.complaint_count-a.complaint_count)
    .slice(0,3).map(r=>r.city+r.complaint_count+'单').join('、');
  const label = key => Number(key.slice(-2))+'月';
  summary(label(month)+'全省政企受理专线投诉'+province.complaint_count+'起'+
    (Number.isFinite(current) ? '，万专线投诉比为'+current.toFixed(1) : '')+'。'+
    (top ? '投诉量较高的地市有'+top+'。' : ''), 4.47);
  const history = data.history || {};
  const keys = Object.keys(history).sort();
  const prior = keys.at(-1);
  const cities = ['杭州','湖州','嘉兴','宁波','绍兴','台州','温州','丽水','金华','衢州','舟山'];
  const byCity = Object.fromEntries((ratio.cities||[]).map(r=>[r.city,r.complaints_per_10000]));
  const series = [];
  if (Number.isFinite(current) && history[prior]?.cities && cities.some(c=>Number.isFinite(history[prior].cities[c]))) {
    series.push({name:label(prior),labels:cities,values:cities.map(c=>history[prior].cities[c]??null)});
  }
  series.push({name:label(month),labels:cities,values:cities.map(c=>byCity[c]??null)});
  chart('各地市万专线投诉比情况', .05, 4.76, 4.55, 2.37, series,
    series.length===2 ? [red,blue] : [blue], {barGapWidthPct:100, barOverlapPct:-95, dataLabelFontFace:'Arial', dataLabelFontSize:7});
  const trend = [...keys,month];
  chart('全省万专线投诉比情况', 4.61, 4.76, 4.42, 2.70, [{
    name:'万专线投诉比', labels:trend.map(k=>(k.endsWith('-01') ? k.slice(0,4)+'年' : '')+label(k)),
    values:trend.map(k=>k===month ? current??null : history[k].province??null)
  }], [blue], {catAxisLabelRotate:-45, barGapWidthPct:270});
  const reasons = data.reason_top5;
  chart('投诉工单原因TOP5', 9.08, 4.76, 4.2, 2.55, [{
    name:'投诉工单数', labels:reasons.map(r=>r.category.replace('用户侧内部线缆','用户侧\n内部线缆').replace('用户现场测试正常','用户现场\n测试正常')),
    values:reasons.map(r=>r.count)
  }], [blue], {dataLabelFormatCode:'0', dataLabelColor:'333333',barGapWidthPct:235, dataLabelFontFace:'Arial'});
  slide.addNotes([month+' 售后投诉处理结果 '+(data.metric_run_id || data.metric_version),
    ...keys.map(k=>k+' '+(history[k].source||'无历史数据'))].join('\n'));
  return slide;
}
module.exports = {addAfterSalesComplaintSlide};

if (require.main === module) {
  const PptxGenJS = require('pptxgenjs');
  const pptx = new PptxGenJS();
  pptx.layout = 'LAYOUT_WIDE';
  pptx.author = 'MonthlyReport';
  pptx.subject = '售后投诉处理情况';
  pptx.theme = {headFontFace: 'Microsoft YaHei', bodyFontFace: 'Microsoft YaHei', lang: 'zh-CN'};
  const data = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
  const background = slide => {
    if (process.env.PPT_TEMPLATE_MASTER) return;
    slide.addImage({path: path.join(__dirname, 'templates/template_background_image1.jpeg'), x: 0, y: 0, w: 13.333, h: 7.5});
  };
  addAfterSalesComplaintSlide(pptx, data.afterSalesComplaint, data.currentMonth, background, 36);
  pptx.writeFile({fileName: process.argv[3]});
}

