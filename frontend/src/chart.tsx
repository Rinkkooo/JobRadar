import { useEffect, useRef } from 'react'
import { BarChart, LineChart } from 'echarts/charts'
import { GridComponent, TooltipComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import { graphic, init, use } from 'echarts/core'
import type { Point } from './api'

use([BarChart, LineChart, GridComponent, TooltipComponent, CanvasRenderer])

export function Chart({ points, label, type = 'bar', dark = false }: {
  points: Point[]; label: string; type?: 'bar' | 'line'; dark?: boolean
}) {
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const node = ref.current
    if (!node) return
    const chart = init(node)
    const ink = dark ? '#aab7ca' : '#607081'
    const gridColor = dark ? '#293448' : '#e8eef4'
    const numeric = { type: 'value', minInterval: 1, axisLabel: { color: ink }, splitLine: { lineStyle: { color: gridColor } } }
    const category = { type: 'category', data: points.map(p => p.label),
      axisLabel: { color: ink, hideOverlap: true, width: 135, overflow: 'truncate' },
      axisTick: { show: false }, axisLine: { lineStyle: { color: gridColor } } }
    const dateLabel = new Intl.DateTimeFormat(document.documentElement.lang, {
      month: 'short', day: 'numeric', timeZone: 'UTC',
    })
    chart.setOption({
      useUTC: true, animationDuration: 300, grid: { left: type === 'bar' ? 10 : 18, right: 20, top: 16, bottom: 13, containLabel: true },
      tooltip: { trigger: 'axis', renderMode: 'richText', confine: true },
      xAxis: type === 'bar' ? numeric : { type: 'time', boundaryGap: [0, 0], splitNumber: 7,
        axisLabel: { color: ink, hideOverlap: true, formatter: (value: number) => dateLabel.format(value) },
        axisLine: category.axisLine },
      yAxis: type === 'bar' ? { ...category, inverse: true } : numeric,
      series: type === 'bar'
        ? [{ type, name: label, data: points.map(p => p.count), barMaxWidth: 17,
            itemStyle: { borderRadius: [0, 6, 6, 0], color: '#5a6ff1' } }]
        : [{ type, name: label, data: points.map(p => [p.label, p.count]), smooth: false, symbol: 'none',
            lineStyle: { color: '#5167ee', width: 2.5 },
            areaStyle: { color: new graphic.LinearGradient(0, 0, 0, 1, [
              { offset: 0, color: 'rgba(92,111,242,0.30)' }, { offset: 1, color: 'rgba(92,111,242,0.01)' },
            ]) } }],
    })
    const observer = new ResizeObserver(() => chart.resize())
    observer.observe(node)
    return () => { observer.disconnect(); chart.dispose() }
  }, [points, type, dark, label])
  return <div className="chart" ref={ref} role="img" aria-label={label} />
}
