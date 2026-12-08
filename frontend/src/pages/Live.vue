<script setup lang="ts">
import { NSelect, NSpin } from 'naive-ui'
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import { fetchJSON } from '@/api/fetch'
import type { LiveOverview, LiveSnapshot } from '@/api/types'
import ErrorBanner from '@/components/ErrorBanner.vue'
import GlossaryTip from '@/components/GlossaryTip.vue'
import KpiCard from '@/components/KpiCard.vue'
import PageHeader from '@/components/PageHeader.vue'
import SubNav from '@/components/SubNav.vue'
import { usePolling } from '@/composables/usePolling'

import AuditTable from './live/AuditTable.vue'
import CyclesTable from './live/CyclesTable.vue'
import ExecutionsTable from './live/ExecutionsTable.vue'
import { auditActionLabel } from './live/labels'
import { badgeCount, cumReturn, num, sliceTime } from './live/logic'
import OverviewPanel from './live/OverviewPanel.vue'
import PositionsTable from './live/PositionsTable.vue'
import StaleIndicator from './live/StaleIndicator.vue'
import TableSkeleton from './live/TableSkeleton.vue'
import TicketPanel from './live/TicketPanel.vue'

/* 实盘 / 纸面前向页 — 旧 static/js/pages/live.js 对等:
 * 六子视图(概览/持仓/循环/执行/审计/Ticket)+ KPI 条 + 多端点独立轮询(5s);
 * 子视图与 /live/:view? 路由同步; mode 筛选仅作用于 positions/equity 两端点;
 * db_exists:false 诚实空态。单端点失败不拖垮其他(usePolling tick 失败静默保留旧值)。 */

/* 分频轮询(设计 §9 Live 分频轮询):
 * - 概览端点 overview 常轮 5s —— 驱动 KPI 四个主数值(总资产/可用/市值)与 hasDb 门,
 *   且是默认落地视图, 必须鲜活。
 * - 其余八个明细端点后台降频 30s(POLL_SLOW): 循环/执行/审计/ticket 是追加型留痕,
 *   预算/守护配置慢变, 持仓/权益只喂 KPI 的慢变副项(持仓数/累计%)—— 30s 足够。
 * - 切入某子视图时对该视图端点 refresh() 即时补一帧, 不必等下一个 30s tick, 兼顾时效。
 * usePolling 的暂停/迟到丢弃/退避机制不受影响: 只是各端点 intervalMs 不同 + 额外手动 refresh。 */
const POLL = 5000
const POLL_SLOW = 30_000

/* 明细端点截断上限 — 请求 URL 与子导航徽章共用单源(改 limit 只动这里):
 * 行数打满上限说明后端仍有行被截断, 徽章转 "500+" 形态(badgeCount), 不冒充精确总数。 */
const CYCLES_LIMIT = 500
const EXECUTIONS_LIMIT = 1000
const AUDIT_LIMIT = 500

const route = useRoute()
const router = useRouter()

const VIEWS = ['overview', 'positions', 'cycles', 'executions', 'audit', 'tickets'] as const
type ViewKey = (typeof VIEWS)[number]
function normalizeView(v: unknown): ViewKey {
  return VIEWS.includes(v as ViewKey) ? (v as ViewKey) : 'overview'
}

const activeView = ref<ViewKey>(normalizeView(route.params.view))
watch(
  () => route.params.view,
  (v) => {
    activeView.value = normalizeView(v)
  },
)
function onView(v: string): void {
  const next = normalizeView(v)
  if (next === activeView.value) return
  activeView.value = next
  // 无参路径默认概览, 其余同步到 /live/<view>
  void router.replace(next === 'overview' ? { name: 'live' } : { name: 'live', params: { view: next } })
}

// ---- 两个仅作用于既定视角的筛选(mode → positions/equity; action → audit) ----
const mode = ref('')
const auditAction = ref('')

function snapshotUrl(): string {
  const params = new URLSearchParams({
    cycles_limit: String(CYCLES_LIMIT),
    executions_limit: String(EXECUTIONS_LIMIT),
    equity_limit: '2000',
    audit_limit: String(AUDIT_LIMIT),
    tickets_limit: '50',
  })
  if (mode.value) params.set('mode', mode.value)
  if (auditAction.value) params.set('audit_action', auditAction.value)
  return `/api/live/snapshot?${params.toString()}`
}

// ---- 双节拍轮询(核销债 D5): overview 5s 心跳驱动主 KPI + StaleIndicator;
//      其余 8 项留痕/预算/配置合并为单次 /api/live/snapshot 30s 慢轮询(单 SQLite 连接 + 单次配置读取) ----
const {
  data: overviewData,
  error: overviewError,
  isStale: overviewStale,
  lastSuccessAt: overviewLastSuccessAt,
} = usePolling<LiveOverview>(() => fetchJSON<LiveOverview>('/api/live/overview'), {
  intervalMs: POLL,
})
const {
  data: snapshotData,
  error: snapshotError,
  loading: snapshotLoading,
  refresh: refreshSnapshot,
} = usePolling<LiveSnapshot>(() => fetchJSON<LiveSnapshot>(snapshotUrl()), {
  intervalMs: POLL_SLOW,
})

// 切入子视图即对聚合快照补一帧(降频后不必等下个 30s tick)
watch(activeView, () => {
  void refreshSnapshot()
})

// ---- 筛选反馈: 切 mode/审计动作时即时刷新聚合快照, 表格降透明度 + 行内 spinner ----
const positionsFiltering = ref(false)
watch(mode, () => {
  positionsFiltering.value = true
  void refreshSnapshot()
})

const auditFiltering = ref(false)
watch(auditAction, () => {
  auditFiltering.value = true
  void refreshSnapshot()
})

watch(snapshotLoading, (l) => {
  if (!l) {
    positionsFiltering.value = false
    auditFiltering.value = false
  }
})

// ---- 派生视图数据 ----
const series = computed(() => snapshotData.value?.equity.series ?? [])
const positions = computed(() => snapshotData.value?.positions.positions ?? [])
const cycles = computed(() => snapshotData.value?.cycles.cycles ?? [])
const executions = computed(() => snapshotData.value?.executions.executions ?? [])
const auditLogs = computed(() => snapshotData.value?.audit.logs ?? [])
const tickets = computed(() => snapshotData.value?.tickets.tickets ?? [])
const budgetData = computed(() => snapshotData.value?.budget ?? null)
const configData = computed(() => snapshotData.value?.config ?? null)
const acct = computed(() => overviewData.value?.latest_account ?? snapshotData.value?.overview.latest_account ?? null)
const posSnapshot = computed(() => sliceTime(snapshotData.value?.positions.snapshot_time))

// 首载错误横幅: 聚合双节拍端点
const bannerMsg = computed(() => overviewError.value?.message || snapshotError.value?.message || '')
const hasDb = computed(() => overviewData.value?.db_exists === true)
const showEmpty = computed(() => overviewData.value !== null && !hasDb.value)

// ---- KPI 条(4 卡) ----
const cum = computed(() => {
  const m = acct.value?.mode
  const s = m ? series.value.filter((r) => r.mode === m) : series.value
  return cumReturn(s, acct.value)
})
const totalAssetText = computed(() => num(acct.value?.total_asset))
const totalAssetSub = computed(
  () => `${sliceTime(acct.value?.snapshot_time) || '无快照'} · ${acct.value?.mode ?? ''}`,
)
const availCashText = computed(() => num(acct.value?.available_cash))
const availCashSub = computed(() => `冻结 ${num(acct.value?.frozen_cash)}`)
const mktValText = computed(() => num(acct.value?.market_value))
const mktValSub = computed(() => {
  const m = acct.value?.mode
  const rows = positions.value
  const n = m ? rows.filter((r) => r.mode === m).length : rows.length
  return `${n} 只持仓`
})

type NavItem = { key: string; label: string; badge?: number | string }
// 截断形态 "500+" 由纯函数 badgeCount 保证并单测; SubNav badge 已放宽 number|string
const subnavItems = computed<NavItem[]>(() => [
  { key: 'overview', label: '概览' },
  { key: 'positions', label: '持仓', badge: positions.value.length },
  { key: 'cycles', label: '循环', badge: badgeCount(cycles.value.length, CYCLES_LIMIT) },
  { key: 'executions', label: '执行', badge: badgeCount(executions.value.length, EXECUTIONS_LIMIT) },
  { key: 'audit', label: '审计', badge: badgeCount(auditLogs.value.length, AUDIT_LIMIT) },
  { key: 'tickets', label: 'Ticket', badge: tickets.value.length },
])

const MODE_OPTIONS = [
  { label: '全部模式', value: '' },
  { label: '纸面 dry_run', value: 'dry_run' },
  { label: '实盘 live', value: 'live' },
]
const AUDIT_ACTIONS = [
  'cycle_start',
  'cycle_end',
  'place_order',
  'reject_order',
  'place_order_failed',
  'execute_failed',
  'cancel_order',
]
const AUDIT_OPTIONS = [
  { label: '全部动作', value: '' },
  ...AUDIT_ACTIONS.map((a) => ({ label: auditActionLabel(a), value: a })),
]
</script>

<template>
  <section data-testid="page-live">
    <PageHeader title="实盘 / 纸面前向">
      auto-trade 交易留痕的只读视图——下方分页查看预算与守护、循环、执行、审计、ticket。<GlossaryTip
        term="dry_run"
        ><span>dry_run</span></GlossaryTip
      >
      为纸面模式。网页永远无法下单或修改交易配置。
    </PageHeader>

    <!-- 连接状态行(R6-01): 常驻显示数据新鲜度, overview 轮询断连时就地转警示 -->
    <StaleIndicator :is-stale="overviewStale" :last-success-at="overviewLastSuccessAt" />

    <ErrorBanner v-if="bannerMsg" :msg="bannerMsg" />

    <!-- KPI 骨架: 首响应前占位, 不让空态 '-' 冒充加载 -->
    <div v-if="overviewData === null" class="kpi-row" data-testid="live-kpi-skeleton">
      <div v-for="i in 4" :key="i" class="card kpi-skeleton" aria-hidden="true"></div>
    </div>

    <!-- KPI 条: 加载后始终渲染(空态显 '-' 占位, 对等旧设计意图 live.js:153) -->
    <div v-else class="kpi-row" data-testid="live-kpi">
      <KpiCard label="总资产" :value="totalAssetText" :sub="totalAssetSub" />
      <KpiCard label="累计收益" :value="cum.text" :tone="cum.tone" :sub="cum.sub" />
      <KpiCard label="可用资金" :value="availCashText" :sub="availCashSub" />
      <KpiCard label="持仓市值" :value="mktValText" :sub="mktValSub" />
    </div>

    <div v-if="showEmpty" class="empty-banner card" data-testid="live-empty">
      暂无交易留痕 — 运行 <code>quant auto-trade --once --enable</code>（dry-run）或
      <code>scripts/seed_paper_trading.py</code> 后生成 data/trading.db。
    </div>

    <template v-if="hasDb">
      <SubNav :items="subnavItems" :model-value="activeView" @update:model-value="onView" />

      <OverviewPanel
        v-if="activeView === 'overview'"
        :ov="overviewData"
        :budget="budgetData"
        :cfg="configData"
        :series="series"
        :equity-loaded="snapshotData !== null"
      />

      <div v-else-if="activeView === 'positions'">
        <div class="view-head">
          <h3 class="view-title">
            <GlossaryTip term="position"><span>当前持仓</span></GlossaryTip>
          </h3>
          <div class="toolbar">
            <NSelect
              v-model:value="mode"
              :options="MODE_OPTIONS"
              size="small"
              style="width: 160px"
              aria-label="按交易模式筛选持仓与权益"
              data-testid="live-mode"
            />
            <NSpin v-if="positionsFiltering" :size="14" data-testid="live-mode-spin" />
            <span v-if="posSnapshot" class="snap t-muted num">快照 {{ posSnapshot }}</span>
          </div>
        </div>
        <div :class="{ filtering: positionsFiltering }">
          <PositionsTable v-if="snapshotData !== null" :rows="positions" />
          <TableSkeleton v-else :cols="7" />
        </div>
      </div>

      <div v-else-if="activeView === 'cycles'">
        <div class="view-head">
          <h3 class="view-title">
            <GlossaryTip term="cycle"><span>交易循环</span></GlossaryTip>
          </h3>
          <span class="view-hint t-muted">展开某行查看该循环的执行明细</span>
        </div>
        <CyclesTable v-if="snapshotData !== null" :cycles="cycles" />
        <TableSkeleton v-else :cols="9" />
      </div>

      <div v-else-if="activeView === 'executions'">
        <div class="view-head">
          <h3 class="view-title">执行留痕</h3>
          <span class="view-hint t-muted"
            >低于<GlossaryTip term="confidence"><span>置信</span></GlossaryTip>阈值的信号不提交下单</span
          >
        </div>
        <ExecutionsTable v-if="snapshotData !== null" :executions="executions" />
        <TableSkeleton v-else :cols="9" />
      </div>

      <div v-else-if="activeView === 'audit'">
        <div class="view-head">
          <h3 class="view-title">
            <GlossaryTip term="audit"><span>审计日志</span></GlossaryTip>
          </h3>
          <div class="toolbar">
            <NSelect
              v-model:value="auditAction"
              :options="AUDIT_OPTIONS"
              size="small"
              style="width: 200px"
              aria-label="按审计动作筛选日志"
              data-testid="audit-action"
            />
            <NSpin v-if="auditFiltering" :size="14" data-testid="audit-action-spin" />
          </div>
        </div>
        <div :class="{ filtering: auditFiltering }">
          <AuditTable v-if="snapshotData !== null" :logs="auditLogs" />
          <TableSkeleton v-else :cols="4" />
        </div>
      </div>

      <div v-else-if="activeView === 'tickets'">
        <div class="view-head">
          <h3 class="view-title">
            <GlossaryTip term="ticket"><span>下单 Ticket</span></GlossaryTip>
          </h3>
        </div>
        <TicketPanel v-if="snapshotData !== null" :tickets="tickets" />
        <TableSkeleton v-else :rows="2" :cols="3" />
      </div>
    </template>
  </section>
</template>

<style scoped>
.empty-banner {
  font-size: 13.5px;
  line-height: 1.7;
  padding: 22px 20px;
}

.empty-banner code {
  color: var(--accent-blue);
  font-size: 12.5px;
}

.kpi-row {
  display: grid;
  gap: var(--gap);
  grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
  margin-bottom: var(--gap);
}

/* KPI 加载骨架(复用 Overview kpi-skeleton 思路): 固定高度脉冲, 数据到达不跳版 */
.kpi-skeleton {
  animation: live-skeleton-pulse 1.4s ease-in-out infinite;
  min-height: 92px;
}

@keyframes live-skeleton-pulse {
  50% {
    opacity: 0.55;
  }
}

/* 筛选中: 表格降透明度(配 toolbar 行内 spinner), 提示用户筛选正在生效 */
.filtering {
  opacity: 0.5;
  transition: opacity var(--dur-fast) var(--ease-out);
}

@media (prefers-reduced-motion: reduce) {
  .kpi-skeleton {
    animation: none;
    opacity: 0.7;
  }
}

.view-head {
  align-items: baseline;
  display: flex;
  flex-wrap: wrap;
  gap: 8px 16px;
  margin-bottom: 10px;
}

.view-title {
  font-size: 15px;
  margin: 0;
}

.view-hint {
  font-size: 12.5px;
}

.toolbar {
  align-items: center;
  display: flex;
  gap: 14px;
  margin-left: auto;
}

.snap {
  font-size: 12px;
}
</style>
