---
name: collect-integration-terminal-inventory
description: 月底手动采集一体化终端库存统计表，按地市、区县、仓库、项目和物资批次分组，直接导出全量Excel，映射字段入库并保存原文件快照。
---
# 终端库存取数
项目根目录运行：
python collector/integration/fetch_terminal_inventory.py --month 2026-11 --mode both

用户在月底最后一个工作日手动执行。month默认北京时间当前月。
复用一体化登录，不从附件复制Cookie。
只调用count-all/export下载同筛选平台Excel，不再请求count-all分页接口。
解析同一份导出文件，将中文列映射为现有数据库字段后入库；原Excel另存为integration_terminal_inventory_export快照，继续供库存利旧算数读取。
必要字段为地市、物料名称、型号、返修物资-正常SN、回收物资-正常SN。空数据、缺列或非Excel响应停止入库。保留导出重复明细，不擅自去重。
导出未提供的接口字段保留空值，不补0；field_audit列出映射列及缺失接口字段。正常SN数量映射至repairSnNofaultNum/recoverySnNofaultNum，不替代有SN总数。
分类固定终端，groupFields包含a.batch_no。物资批次batchNo与采集批次分别保留。
file保存原始导出和派生的标准化Excel；database使用临时文件，保存原始表及两份工作簿快照；both同时保留文件与数据库。两份文件来自同一次导出，不是两次取数。
每次执行生成新采集快照，原始行由公共导入器按哈希复用，不能跨快照相加库存。
检查record_count、field_audit、导入失败数、snapshot_id及平台导出；不再使用分页total校验。平台是否存在导出数量上限须在线上核实，不以本地测试代替验证。
month是库存快照登记月份，不是历史时点过滤条件。采集的是运行时库存，补历史月报应使用当时保存的快照或库存原表。
本技能不计算利旧率，不改变终端回收算法。
