/** 纯前端数据层的公共类型：与全栈版后端返回的结构保持一致，换回后端时页面不用改。 */

export type EntryRow = {
  id: number
  status: string
  pending: boolean
  abnormal: boolean
  [field: string]: string | number | boolean
}

export type ModuleMeta = {
  key: string
  name: string
  entity: string
  desc: string
  fields: string[]
  statuses: string[]
  actions: string[]
  actionTargets: Record<string, string>
  metrics: string[]
}

export type PageResult = {
  items: EntryRow[]
  total: number
  page: number
  size: number
}

export type ActionResult = {
  ok: boolean
  message: string
}

export type OverviewResult = {
  cards: { label: string; value: number }[]
  modules: { name: string; created: number; pending: number; abnormal: number }[]
}

export type TimecodePreviewRow = {
  分段编号: string
  供应商: string
  起始时码帧: number
  结束时码帧: number
  偏移毫秒: number
  节目起始毫秒: number
  节目结束毫秒: number
  节目起始秒: number
  节目结束秒: number
  节目起始时码: string
  节目结束时码: string
  是否有效: boolean
  超界原因: string
  重复标记: boolean
}

export type TimecodePreview = {
  数据源: string
  供应商: string
  帧率: number
  原点秒: number
  总条数: number
  有效条数: number
  无效条数: number
  rows: TimecodePreviewRow[]
}

export type ClaimableSegment = TimecodePreviewRow & {
  批次编号: string
  数据源: string
  已对齐: boolean
}

export type AlignmentDecision = {
  ok: boolean
  采用批次编号: string
  供应商: string
  分段编号: string
  节目起始毫秒: number
  节目结束毫秒: number
  节目起始秒: number
  节目结束秒: number
  首段编号: string | null
  首段是否需要重审: boolean
  本分段是否已对齐: boolean
  对齐编号?: string
  新建对齐条目?: boolean
}

export type OriginCorrection = {
  原批次编号: string
  新批次编号: string
  供应商: string
  新原点秒: number
  重算分段数: number
  首段编号: string | null
  首段是否需要重审: boolean
  需重审分段: TimecodePreviewRow[]
  重新可用分段: TimecodePreviewRow[]
}
