import { request } from './client'
import type {
  AlignmentDecision,
  ClaimableSegment,
  OriginCorrection,
  TimecodePreview,
} from '@/data/types'

export type ImportForm = {
  source_ref: string
  supplier: string
  fps: number
  origin_seconds: number
  raw_csv: string
}

async function postJson<T>(path: string, body: unknown): Promise<T> {
  const response = await request(path, {
    method: 'POST',
    body: JSON.stringify(body),
  })
  if (!response.ok) {
    const detail = await response.json().catch(() => ({}))
    throw new Error(detail.message ?? `接口返回 ${response.status}，操作未生效`)
  }
  return (await response.json()) as T
}

/** 导入预览：换算节目时码、标出超界原因，不落库。 */
export function previewTimecode(form: ImportForm): Promise<TimecodePreview> {
  return postJson('/api/timecode-import/preview', form)
}

/** 确认导入：有效分段登记供应批次，同供应商同段重报不新增。 */
export function confirmTimecode(form: ImportForm): Promise<Record<string, unknown>> {
  return postJson('/api/timecode-import/confirm', form)
}

/** 供片方更正批次原点，返回首段是否需要重审。 */
export function correctOrigin(
  supplier: string,
  sourceRef: string,
  newOriginSeconds: number,
): Promise<OriginCorrection> {
  return postJson('/api/timecode-import/correct-origin', {
    supplier,
    source_ref: sourceRef,
    new_origin_seconds: newOriginSeconds,
  })
}

/** 字幕对齐页领取本批可用分段（超界分段不会返回）。 */
export async function claimSegments(supplier?: string): Promise<ClaimableSegment[]> {
  const query = supplier ? `?supplier=${encodeURIComponent(supplier)}` : ''
  const response = await request(`/api/timecode-import/claim${query}`)
  if (!response.ok) throw new Error('可用分段读取失败')
  const payload = (await response.json()) as { items: ClaimableSegment[] }
  return payload.items
}

/** 提交新的对齐请求，回带采用批次与首段重审结论。 */
export function requestAlignment(
  supplier: string,
  segmentCode: string,
): Promise<AlignmentDecision> {
  return postJson('/api/timecode-import/alignment-requests', {
    supplier,
    segment_code: segmentCode,
  })
}
