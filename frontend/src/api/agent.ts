/** 整改代办签收核验台的接口封装与类型（对应后端 /api/agent）。 */
import { fetchJson, request } from './client'

export interface AuthorityCheck {
  code: string
  label: string
  ok: boolean
  detail: string
}

export interface AgentEvent {
  时间: string
  动作: string
  经办人?: string | null
  设备?: string | null
  说明: string
}

export interface Receipt {
  id: number
  回执编号: string
  通知编号: string
  状态: string
  幂等令牌: string
  发起代理人: string
  实际经办人: string | null
  实际经办步骤: string | null
  实际经办时间: string | null
  授权来源: string | null
  授权快照: Record<string, string> | null
  设备标识?: string | null
  设备名称?: string | null
  渠道?: string | null
  纸单号?: string | null
  请求时间?: string
  创建时间?: string
  签收时间?: string | null
  完成时间?: string | null
  事件: AgentEvent[]
  [key: string]: unknown
}

export interface OpenRow {
  id: number
  通知编号: string
  操作人: string
  设备标识: string
  设备名称: string
  打开时间: string
  页面: string
  说明: string
}

export interface Grant {
  id: number
  委托编号: string
  委托人: string
  代理人: string
  授权区域: string
  授权证照编号: string
  授权事项: string
  委托日期: string
  有效期起: string
  有效期止: string
  状态: string
  授权来源说明: string
}

export interface NoticeView {
  id: number
  通知编号: string
  通知文号?: string
  检查部门: string
  责任范围: string
  department_scope: string
  整改事项: string
  整改要求?: string
  整改期限: string
  通知责任人: string
  证照编号: string
  证照名称: string
  通知时持有人: string
  签收状态: string
  签收回执编号: string | null
  纸单号: string | null
  纸单接收人: string | null
  纸单经办时间: string | null
  纸单核销状态: string
  纸单核销人: string | null
  纸单核销时间: string | null
  备注?: string
  current_holder: string
  transfer_no: string | null
  receipts: Receipt[]
  opens: OpenRow[]
  completed_receipt: Receipt | null
  inflight_receipt: Receipt | null
  hints: { key: string; actor?: string; text: string; token?: string; receipt_no?: string; grant_no?: string }[]
  paper_pending: boolean
  [key: string]: unknown
}

export interface Attempt {
  id: number
  时间: string
  通知编号: string
  经办人: string
  设备标识?: string
  设备名称?: string
  授权来源?: string
  渠道?: string
  受理结果: string
  原因: string
  核验明细: AuthorityCheck[]
}

export interface ReceiptFact {
  通知编号: string
  回执编号: string
  实际经办人: string
  授权来源: string
  实际经办步骤: string
  实际经办时间: string
  签收时间: string
  设备名称?: string
}

export interface TakeoverFacts {
  接管时间: string
  接管人: string
  已签收回执: ReceiptFact[]
  在途回执: { 通知编号: string; 回执编号: string; 状态: string }[]
  未签收通知: string[]
  待核销纸单: { 通知编号: string; 纸单号: string | null; 纸单接收人: string | null }[]
  后续整改依据: string[]
}

export interface Transfer {
  id: number
  转交编号: string
  证照编号: string
  证照名称: string
  原持有人: string
  新持有人: string
  登记人: string
  登记时间: string
  生效时间: string
  状态: string
  接管状态: string
  接管人: string | null
  接管时间: string | null
  登记说明: string
  登记时回执摘要: { 通知编号: string; 回执编号: string | null; 状态: string }[]
  接管事实: TakeoverFacts | null
}

export interface Followup {
  id: number
  任务编号: string
  通知编号: string
  整改事项: string
  整改要求?: string
  整改期限: string
  责任范围: string
  责任人: string
  状态: string
  依据类型: string
  依据回执编号: string
  授权来源: string
  依据事实: string
  来源转交编号: string
  创建时间: string
  启动时间: string | null
}

export interface CertificateRow {
  id: number
  证照名称: string
  发证机关: string
  有效期: string
  证照编号: string
  持有人: string
  年检日期: string
  备注?: string
  持有人沿革?: { 持有人: string; 起止?: string; 起始?: string; 依据: string }[]
}

export interface Guidance {
  headline: string
  who_can_sign_original_notice: { notice: string; who: string; basis: string; state: string }[]
  who_confirms_followup: { who: string; basis: string; state: string }
  invariants: string[]
}

export interface Board {
  ok: boolean
  server_time: string
  scenario: { persons: Record<string, string>; notices: string[]; tokens: Record<string, string> }
  notices: NoticeView[]
  grants: Grant[]
  receipts: Receipt[]
  opens: OpenRow[]
  attempts: Attempt[]
  transfers: Transfer[]
  followups: Followup[]
  certificates: CertificateRow[]
  guidance: Guidance
}

export interface SignForm {
  notice_no: string
  agent: string
  device_id?: string
  device_name?: string
  token?: string
  grant_no?: string | null
  channel?: string
  actual_step?: string
  handled_at?: string
  paper_no?: string
  write_off_paper?: boolean
}

export interface ActionResult {
  ok: boolean
  message: string
  [key: string]: unknown
}

export interface SubmitResult extends ActionResult {
  idempotent?: boolean
  duplicate?: boolean
  checks?: AuthorityCheck[]
  chain?: string
  receipt?: Receipt
  notice?: NoticeView
}

export interface TakeoverResult extends ActionResult {
  transfer?: Transfer
  facts?: TakeoverFacts
  followups?: Followup[]
  created?: Followup[]
}

async function postJson<T>(path: string, body: unknown): Promise<T> {
  const response = await request(path, {
    method: 'POST',
    body: JSON.stringify(body ?? {}),
  })
  return (await response.json()) as T
}

export const agentApi = {
  board: () => fetchJson<Board>('/api/agent/scenario'),
  receiptLookup: (key: string) =>
    fetchJson<{ ok: boolean; message: string; receipt?: Receipt }>(
      `/api/agent/receipts/${encodeURIComponent(key)}`,
    ),
  authority: (noticeNo: string, agent: string, grantNo?: string | null) =>
    fetchJson<{ ok: boolean; message: string; checks: AuthorityCheck[]; chain?: string }>(
      `/api/agent/authority?notice_no=${encodeURIComponent(noticeNo)}&agent=${encodeURIComponent(agent)}${
        grantNo ? `&grant_no=${encodeURIComponent(grantNo)}` : ''
      }`,
    ),
  recordOpen: (body: { notice_no: string; agent: string; device_id?: string; device_name?: string; note?: string }) =>
    postJson<ActionResult>('/api/agent/open', body),
  submitSign: (form: SignForm) => postJson<SubmitResult>('/api/agent/sign/submit', form),
  writeOffPaper: (noticeNo: string, operator: string) =>
    postJson<ActionResult>('/api/agent/paper/write-off', { notice_no: noticeNo, operator }),
  takeover: (transferId: number, operator: string) =>
    postJson<TakeoverResult>(`/api/agent/transfer/${transferId}/takeover`, { operator }),
  startFollowup: (taskId: number, operator: string) =>
    postJson<ActionResult>(`/api/agent/followup/${taskId}/start`, { operator }),
  reset: () => postJson<Board>('/api/agent/reset', {}),
}
