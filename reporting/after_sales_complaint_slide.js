const fs = require('fs');
const path = require('path');

function addAfterSalesComplaintSlide(pptx, data, month, background, page = 36) {
  const slide = pptx.addSlide();
  if (background) background(slide);
  const text = (value, x, y, w, h, size = 16, extra = {}) => slide.addText(value, {
    x, y, w, h, fontFace: 'Microsoft YaHei', fontSize: size, color: '1F4E79',
    margin: 0, breakLine: false, valign: 'mid', ...extra,
  });
  text('售后投诉处理情况', .35, .11, 10, .51, 30, {color: 'FFFFFF', bold: true});
  if (!data) {
    text(`${month}售后投诉处理指标待计算，请先运行对应算数技能。`, .5, 1.4, 12, 1, 22);
    return slide;
  }
  text('1. 投诉工单处理时长分析', .4, .91, 12, .33, 21, {bold: true});
  text(data.narrative + '\n' + data.sla_narrative.replace(/。$/, '') + '。', .6, 1.32, 12.1, .65, 15);
  const chart = (series, x, y, w, h, title, colors, maximum, decimals = 1, legend = false) => {
    slide.addChart(pptx.ChartType.bar, series, {
      x, y, w, h, barDir: 'col', catAxisLabelFontSize: 12, valAxisLabelFontSize: 10,
      showValue: true, dataLabelPosition: 'outEnd', dataLabelFormatCode: decimals ? '0.0' : '0',
      dataLabelColor: '1F4E79', dataLabelBkgrdColor: 'FFFFFF', dataLabelFontSize: 12,
      showTitle: true, title, titleFontFace: 'Microsoft YaHei', titleFontSize: 16,
      chartColors: colors, showLegend: legend, legendPos: 't', legendFontSize: 11,
      showBorder: false, showCatName: false, showCatNameOnLabel: false,
      valAxisMinVal: 0, valAxisMaxVal: maximum,
      showValAxis: false, valAxisLineShow: false,
      catAxisLineColor: 'BFBFBF', valGridLine: {style: 'none'},
      showShadow: false, showMarker: false,
      showPlotArea: false, showChartArea: false,
      fontFace: 'Microsoft YaHei',
    });
  };
  const city = data.city_ranking;
  chart([{name: '平均处理时长', labels: city.map(r => r.city), values: city.map(r => r.average_hours)}],
    .4, 2.02, 7, 2.43, '各地市投诉处理时长（小时）', ['4F81BD'], Math.max(2.5, ...city.map(r => r.average_hours * 1.25)));
  chart([
    {name: '标准处理时长', labels: data.levels.map(r => r.level), values: data.levels.map(r => r.standard_hours)},
    {name: '实际平均处理时长', labels: data.levels.map(r => r.level), values: data.levels.map(r => r.average_hours)},
  ], 7.55, 2.02, 5.3, 2.43, '按保障等级分析（小时）', ['4F81BD', 'C0504D'], 10, 1, true);
  text('2. 投诉工单原因分析', .4, 4.62, 12, .33, 21, {bold: true});
  const sample = data.quality['原因样本'] || 0;
  text(`${parseInt(month.slice(-2), 10)}月专线专网投诉${data.province.complaint_count}单，完成建议非空${sample}单；原因未匹配${data.quality['原因未匹配'] || 0}单。`, .6, 5.02, 12.1, .35, 15);
  const reasons = data.reason_top5;
  if (reasons.length) chart([{name: '工单数', labels: reasons.map(r => r.category), values: reasons.map(r => r.count)}],
    .4, 5.39, 8, 1.71, '投诉工单原因TOP5', ['4F81BD'], Math.max(...reasons.map(r => r.count)) * 1.35, 0);
  text(`时长统计依据\n有效时长工单：${data.province.valid_duration_count}单\n时间缺失/异常：${data.province.complaint_count - data.province.valid_duration_count}单\nSLA超时：${data.province.sla_exceeded_count}单`, 8.9, 5.5, 3.8, 1.35, 14, {breakLine: false});
  text('注：录入时间采用派单时间；缺失或倒置时间不计入平均；逐单判断SLA，分类未匹配保留明细。', .4, 7.18, 11.9, .18, 9.5, {color: '555555'});
  text(String(page), 12.55, 7.14, .35, .23, 12, {color: 'D9A300', align: 'right'});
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
