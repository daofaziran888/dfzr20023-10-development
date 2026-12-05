<template>
  <section class="ag-page" data-testid="agent-view">
    <header class="page-head">
      <div>
        <h2>整改代办签收核验台</h2>
        <p class="page-desc">
          新增「核验签收代理」步骤：跨合规检查（检查部门确认的责任范围）与证照管理（证照持有人/转交）核验权限，
          按整改通知产出整改代办回执，记录证照持有人授权的代理人实际办了哪一步。
        </p>
      </div>
      <div class="page-actions ag-head-actions">
        <button class="btn" data-testid="refresh-board" type="button" :disabled="loading" @click="reload">
          {{ loading ? '读取中…' : '刷新看板' }}
        </button>
        <button class="btn primary" data-testid="open-sign" type="button" @click="openSign()">
          核验代理并签收
        </button>
        <button class="btn" data-testid="reset-scenario" type="button" :disabled="busyKey === 'reset'" @click="resetScenario">
          {{ busyKey === 'reset' ? '重置中…' : '重置演练场景' }}
        </button>
      </div>
    </header>

    <div v-if="loadError" class="ag-banner bad" data-testid="load-error">{{ loadError }}</div>
    <div v-if="pageMessage" :class="['ag-banner', pageMessage.ok ? 'ok' : 'bad']" data-testid="page-message">
      {{ pageMessage.text }}
    </div>

    <!-- 权限态势与角色说明（在途 + 交接生效时必须讲清谁能签收、谁确认整改） -->
    <section class="ag-guidance" data-testid="guidance">
      <h3>当前态势：谁还能按原通知签收，谁确认后续整改</h3>
      <p class="ag-headline" data-testid="guidance-headline">{{ board?.guidance.headline || '正在加载场景…' }}</p>
      <div class="ag-role-grid">
        <article
          v-for="item in board?.guidance.who_can_sign_original_notice ?? []"
          :key="item.notice"
          class="ag-role-card"
          :data-testid="`role-${item.notice}`"
        >
          <header>
            <span class="ag-tag">原通知 {{ item.notice }}</span>
            <strong>{{ item.who }}</strong>
          </header>
          <p>{{ item.basis }}</p>
          <footer>当前可办状态：<b>{{ item.state }}</b></footer>
        </article>
        <article class="ag-role-card ag-role-bing" data-testid="role-followup">
          <header>
            <span class="ag-tag">后续整改确认</span>
            <strong>{{ board?.guidance.who_confirms_followup.who ?? '丙' }}（证照新持有人）</strong>
          </header>
          <p>{{ board?.guidance.who_confirms_followup.basis }}</p>
          <footer>接管状态：<b>{{ board?.guidance.who_confirms_followup.state }}</b></footer>
        </article>
      </div>
      <ul class="ag-invariants">
        <li v-for="(rule, index) in board?.guidance.invariants ?? []" :key="index">{{ rule }}</li>
      </ul>
    </section>

    <div class="stat-row">
      <article class="stat-card"><span class="stat-label">整改通知</span><strong class="stat-value">{{ stats.notices }}</strong></article>
      <article class="stat-card"><span class="stat-label">有效代办回执</span><strong class="stat-value ag-num-ok">{{ stats.signed }}</strong></article>
      <article class="stat-card"><span class="stat-label">签收在途</span><strong class="stat-value ag-num-warn">{{ stats.inflight }}</strong></article>
      <article class="stat-card"><span class="stat-label">拒绝受理记录</span><strong class="stat-value ag-num-bad">{{ stats.attempts }}</strong></article>
      <article class="stat-card"><span class="stat-label">待核销纸单</span><strong class="stat-value ag-num-warn">{{ stats.paperPending }}</strong></article>
      <article class="stat-card"><span class="stat-label">丙的后续整改任务</span><strong class="stat-value">{{ stats.followups }}</strong></article>
    </div>

    <!-- 脚本演练 -->
    <section class="ag-panel" data-testid="walkthrough">
      <h3>脚本演练（甲离岗 → A19 在途 → 转交丙 → 补交/越权/重开 → 丙接管）</h3>
      <p class="ag-panel-desc">按需求叙事顺序一键执行；每一步都调用真实后端规则，拒绝类步骤以“成功拦截”为预期。任意时刻可点「重置演练场景」重来。</p>
      <div class="ag-steps">
        <article
          v-for="step in WALK_STEPS"
          :key="step.id"
          class="ag-step"
          :data-testid="`walk-step-${step.id}`"
        >
          <div class="ag-step-head">
            <span class="ag-step-no">{{ step.no }}</span>
            <strong>{{ step.title }}</strong>
          </div>
          <p>{{ step.desc }}</p>
          <div class="ag-step-actions">
            <button
              class="btn primary"
              :data-testid="`walk-btn-${step.id}`"
              type="button"
              :disabled="busyKey === step.id"
              @click="runWalk(step.id)"
            >
              {{ busyKey === step.id ? '执行中…' : step.button }}
            </button>
          </div>
          <div
            v-if="walkResults[step.id]"
            :class="['ag-step-result', `tone-${walkResults[step.id]?.tone}`]"
            data-testid="walk-result"
          >
            <span class="ag-result-icon">{{ resultIcon(walkResults[step.id]?.tone) }}</span>
            <span>{{ walkResults[step.id]?.message }}</span>
          </div>
        </article>
      </div>
    </section>

    <!-- 整改通知台账 -->
    <section class="ag-panel">
      <h3>整改通知台账（合规检查模块联动，含检查部门确认的责任范围）</h3>
      <div class="table-scroll">
        <table class="data-table ag-table" data-testid="notice-table">
          <thead>
            <tr>
              <th>通知编号</th>
              <th>检查部门 / 责任范围</th>
              <th>整改事项</th>
              <th>责任人 / 证照持有人</th>
              <th>签收状态</th>
              <th>纸单</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="n in board?.notices ?? []"
              :key="n.通知编号"
              :data-testid="`agent-notice-${n.通知编号}`"
              :data-status="n.签收状态"
            >
              <td>
                <strong>{{ n.通知编号 }}</strong>
                <div class="ag-sub">{{ n.通知文号 }}</div>
              </td>
              <td>
                <div>{{ n.检查部门 }}</div>
                <span :class="['ag-badge', regionBadge(n.department_scope)]">{{ n.department_scope }}（检查部门确认）</span>
              </td>
              <td class="ag-wrap">
                <div>{{ n.整改事项 }}</div>
                <div class="ag-sub">期限：{{ n.整改期限 }}</div>
              </td>
              <td class="ag-wrap">
                <div>通知责任人：{{ n.通知责任人 }}</div>
                <div>通知时持有人：{{ n.通知时持有人 }}</div>
                <div>现行持有人：<b>{{ n.current_holder }}</b><span v-if="n.transfer_no" class="ag-sub">（{{ n.transfer_no }}）</span></div>
                <div class="ag-sub">{{ n.证照编号 }}</div>
              </td>
              <td>
                <span :class="['ag-badge', statusBadge(n.签收状态)]" data-testid="notice-sign-status">{{ n.签收状态 }}</span>
                <div v-if="n.签收回执编号" class="ag-sub mono">{{ n.签收回执编号 }}</div>
              </td>
              <td class="ag-wrap">
                <template v-if="n.纸单号">
                  <div class="mono">{{ n.纸单号 }}</div>
                  <div class="ag-sub">接收：{{ n.纸单接收人 }}｜经办：{{ n.纸单经办时间 }}</div>
                  <span :class="['ag-badge', statusBadge(n.纸单核销状态)]">{{ n.纸单核销状态 }}</span>
                  <div v-if="n.纸单核销人" class="ag-sub">{{ n.纸单核销人 }} @ {{ n.纸单核销时间 }}</div>
                </template>
                <span v-else class="ag-sub">无纸质送达单</span>
              </td>
              <td class="row-actions ag-row-actions">
                <button class="link" :data-testid="`sign-${n.通知编号}`" type="button" @click="openSign(n.通知编号)">核验/签收</button>
                <button class="link" :data-testid="`open-${n.通知编号}`" type="button" @click="quickRecordOpen(n)">记录打开</button>
                <button v-if="n.paper_pending" class="link ag-link-warn" :data-testid="`writeoff-${n.通知编号}`" type="button" @click="quickWriteOff(n)">核销纸单</button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <p class="ag-panel-note">提示：在签收页上「打开」只写打开记录（A20 仅在乙电脑打开即属此类），不产生回执、不算已签。</p>
    </section>

    <div class="ag-grid-2">
      <!-- 授权委托 -->
      <section class="ag-panel" data-testid="grant-panel">
        <h3>签收代理授权（范围须同时匹配责任范围与证照持有人）</h3>
        <div class="table-scroll">
          <table class="data-table ag-table">
            <thead>
              <tr><th>委托编号</th><th>委托人→代理人</th><th>授权区域</th><th>授权证照</th><th>有效期/状态</th></tr>
            </thead>
            <tbody>
              <tr v-for="g in board?.grants ?? []" :key="g.委托编号" :data-testid="`grant-${g.委托编号}`">
                <td class="mono"><strong>{{ g.委托编号 }}</strong><div class="ag-sub">{{ g.授权事项 }}</div></td>
                <td>{{ g.委托人 }} → <b>{{ g.代理人 }}</b></td>
                <td><span :class="['ag-badge', regionBadge(g.授权区域)]">{{ g.授权区域 }}</span></td>
                <td class="mono ag-wrap">{{ g.授权证照编号 }}</td>
                <td class="ag-wrap">
                  <div class="ag-sub">{{ g.有效期起 }} 至 {{ g.有效期止 }}</div>
                  <span :class="['ag-badge', statusBadge(g.状态)]">{{ g.状态 }}</span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <p class="ag-panel-note">
          跨模块核验：授权区域与 <code>audit_check.责任范围</code> 比对；委托人须与 <code>certificate.持有人</code>
          及生效转交单一致。南区委托 WT-JIA-YI-NAN-2025 对北区 A19/A20 一律越权拒绝。
        </p>
      </section>

      <!-- 证照转交与接管 -->
      <section class="ag-panel" data-testid="transfer-panel">
        <h3>证照管理：转交登记与丙工作台接管（读取整改代办回执）</h3>
        <template v-for="t in board?.transfers ?? []" :key="t.id">
          <div class="ag-transfer-card" :data-testid="`transfer-${t.转交编号}`">
            <div class="ag-transfer-title">
              <span class="mono strong">{{ t.转交编号 }}</span>
              <span :class="['ag-badge', statusBadge(t.接管状态)]">接管：{{ t.接管状态 }}</span>
              <span :class="['ag-badge', statusBadge(t.状态)]">转交：{{ t.状态 }}</span>
            </div>
            <dl class="ag-dl">
              <dt>证照</dt><dd class="mono">{{ t.证照编号 }}｜{{ t.证照名称 }}</dd>
              <dt>持有人变动</dt><dd><b>{{ t.原持有人 }}</b> → <b class="ag-num-ok">{{ t.新持有人 }}</b>（登记人：{{ t.登记人 }}）</dd>
              <dt>登记/生效</dt><dd>{{ t.登记时间 }} 登记；{{ t.生效时间 }} 生效</dd>
              <dt>接管人</dt><dd>{{ t.接管人 ?? '—' }}<span v-if="t.接管时间" class="ag-sub">（{{ t.接管时间 }}）</span></dd>
            </dl>
            <div class="ag-actions-line">
              <button class="btn primary" data-testid="takeover-btn" type="button" :disabled="busyKey === 'takeover'" @click="quickTakeover(t.id)">
                {{ busyKey === 'takeover' ? '接管处理中…' : t.接管状态 === '已接管' ? '重新读取回执并刷新接管事实' : '丙办理接管' }}
              </button>
            </div>
            <div v-if="t.接管事实" class="ag-facts" data-testid="takeover-facts">
              <h4>接管读取到的事实（丙据此开始后续整改）</h4>
              <ul class="ag-basis">
                <li v-for="(basis, i) in t.接管事实.后续整改依据" :key="i" class="ag-basis-ok">✓ {{ basis }}</li>
                <li v-if="!t.接管事实.后续整改依据.length" class="ag-sub">暂无已生效回执</li>
              </ul>
              <p class="ag-fact-line">
                乙纸单核销义务：
                <span v-if="t.接管事实.待核销纸单.length" class="ag-num-bad">
                  仍需核销 {{ t.接管事实.待核销纸单.length }} 张（{{ t.接管事实.待核销纸单.map((p) => `${p.通知编号}/${p.纸单号}`).join('、') }}）
                </span>
                <span v-else class="ag-num-ok">无待核销纸单（A19 纸单已随回执核销）</span>
              </p>
              <p class="ag-fact-line">
                未签收通知：
                <span v-if="t.接管事实.未签收通知.length" class="ag-num-warn">{{ t.接管事实.未签收通知.join('、') }}（需丙本人签收或重新授权）</span>
                <span v-else class="ag-num-ok">无</span>
              </p>
            </div>
          </div>
        </template>

        <h4 class="ag-subhead">丙的后续整改任务（依据代办回执生成）</h4>
        <div class="table-scroll">
          <table class="data-table ag-table">
            <thead><tr><th>任务编号</th><th>通知</th><th>责任人</th><th>状态</th><th>依据事实</th><th>操作</th></tr></thead>
            <tbody>
              <tr v-for="f in board?.followups ?? []" :key="f.id" :data-testid="`followup-${f.通知编号}`">
                <td class="mono">{{ f.任务编号 }}</td>
                <td><strong>{{ f.通知编号 }}</strong></td>
                <td>{{ f.责任人 }}</td>
                <td><span :class="['ag-badge', statusBadge(f.状态)]">{{ f.状态 }}</span></td>
                <td class="ag-wrap ag-basis-cell">{{ f.依据事实 }}</td>
                <td>
                  <button v-if="f.状态 === '待启动'" class="link" :data-testid="`start-followup-${f.通知编号}`" type="button" @click="startTask(f)">确认开始整改</button>
                  <span v-else class="ag-sub">{{ f.启动时间 }}</span>
                </td>
              </tr>
              <tr v-if="!(board?.followups?.length)">
                <td colspan="6" class="empty-state">丙办理接管后，将按有效代办回执自动生成后续整改任务</td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>
    </div>

    <!-- 回执与断线重开 -->
    <section class="ag-panel" data-testid="receipt-panel">
      <h3>整改代办回执（一位有效经办人；原经办可凭令牌/回执号断线重开）</h3>
      <form class="ag-reopen-bar" @submit.prevent="doReopen">
        <input v-model="reopenKey" class="ag-input" data-testid="reopen-input" placeholder="输入回执编号或签收令牌，如 SIGN-A19-YI-20261204-01" />
        <button class="btn" data-testid="reopen-btn" type="submit">重开查结果</button>
      </form>
      <div v-if="reopenResult" :class="['ag-banner', reopenResult.ok ? 'ok' : 'bad']" data-testid="reopen-result">
        {{ reopenResult.message }}
        <div v-if="reopenResult.receipt" class="ag-reopen-detail">
          回执 {{ reopenResult.receipt.回执编号 }}｜状态 {{ reopenResult.receipt.状态 }}｜经办人 {{ reopenResult.receipt.实际经办人 ?? '（尚未完成）' }}
        </div>
      </div>

      <div class="ag-receipt-grid">
        <article v-for="r in board?.receipts ?? []" :key="r.id" class="ag-receipt-card" :data-testid="`receipt-${r.回执编号}`">
          <header>
            <span class="mono strong">{{ r.回执编号 }}</span>
            <span :class="['ag-badge', statusBadge(r.状态)]" data-testid="receipt-status">{{ r.状态 }}</span>
            <span class="ag-tag">通知 {{ r.通知编号 }}</span>
          </header>
          <dl class="ag-dl ag-dl-cols">
            <dt>实际经办人</dt><dd><b>{{ r.实际经办人 ?? '—（在途未返回）' }}</b></dd>
            <dt>授权来源</dt><dd class="mono">{{ r.授权来源 ?? '—' }}</dd>
            <dt>实际经办步骤</dt><dd class="ag-wrap">{{ r.实际经办步骤 ?? '—' }}</dd>
            <dt>实际经办时间</dt><dd>{{ r.实际经办时间 ?? '—' }}</dd>
            <dt>签收完成时间</dt><dd>{{ r.签收时间 ?? '—' }}</dd>
            <dt>提交设备</dt><dd>{{ r.设备名称 ?? r.设备标识 ?? '—' }}<span class="ag-sub mono" v-if="r.设备标识">（{{ r.设备标识 }}）</span></dd>
            <dt>幂等令牌</dt><dd class="mono">{{ r.幂等令牌 }}</dd>
            <dt>纸单</dt><dd class="mono">{{ r.纸单号 ?? '—' }}</dd>
          </dl>
          <ol class="ag-events" data-testid="receipt-events">
            <li v-for="(ev, i) in r.事件" :key="i">
              <span class="ag-event-time">{{ ev.时间 }}</span>
              <span class="ag-event-action">{{ ev.动作 }}</span>
              <span class="ag-event-detail">{{ ev.说明 }}<em v-if="ev.经办人">（{{ ev.经办人 }}<template v-if="ev.设备">／{{ ev.设备 }}</template>）</em></span>
            </li>
          </ol>
        </article>
      </div>
    </section>

    <div class="ag-grid-2">
      <!-- 拒绝受理记录 -->
      <section class="ag-panel" data-testid="attempt-panel">
        <h3>越权 / 重复提交拒绝受理记录</h3>
        <div class="table-scroll">
          <table class="data-table ag-table">
            <thead><tr><th>时间</th><th>通知/人</th><th>授权</th><th>结论与核验</th></tr></thead>
            <tbody>
              <tr v-for="a in board?.attempts ?? []" :key="a.id" :data-testid="`attempt-${a.id}`">
                <td class="ag-sub">{{ a.时间 }}</td>
                <td>{{ a.通知编号 }}｜{{ a.经办人 }}<div class="ag-sub">{{ a.设备名称 ?? a.设备标识 }}</div></td>
                <td class="mono">{{ a.授权来源 ?? '—' }}</td>
                <td class="ag-wrap">
                  <span class="ag-badge bad">{{ a.受理结果 }}</span>
                  <div>{{ a.原因 }}</div>
                  <details class="ag-checks-details">
                    <summary>核验明细（{{ a.核验明细.length }} 项）</summary>
                    <ul class="ag-checks">
                      <li v-for="(c, i) in a.核验明细" :key="i" :class="c.ok ? 'chk-ok' : 'chk-bad'">
                        {{ c.ok ? '✓' : '✗' }} <b>{{ c.label }}</b>：{{ c.detail }}
                      </li>
                    </ul>
                  </details>
                </td>
              </tr>
              <tr v-if="!(board?.attempts?.length)">
                <td colspan="4" class="empty-state">暂无拒绝记录（演练步骤 4/5 会产生）</td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>

      <!-- 打开记录 -->
      <section class="ag-panel" data-testid="open-panel">
        <h3>签收页打开记录（打开 ≠ 签收）</h3>
        <div class="table-scroll">
          <table class="data-table ag-table">
            <thead><tr><th>时间</th><th>通知</th><th>操作人/设备</th><th>说明</th></tr></thead>
            <tbody>
              <tr v-for="o in board?.opens ?? []" :key="o.id" :data-testid="`open-${o.id}`">
                <td class="ag-sub">{{ o.打开时间 }}</td>
                <td><strong>{{ o.通知编号 }}</strong></td>
                <td>{{ o.操作人 }}<div class="ag-sub">{{ o.设备名称 }}（{{ o.设备标识 }}）</div></td>
                <td class="ag-wrap">{{ o.说明 }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>
    </div>

    <!-- 签收/核验对话框 -->
    <div v-if="showSign" class="modal-backdrop" data-testid="sign-modal" @click.self="closeSign">
      <form class="modal ag-sign-modal" data-testid="sign-form" @submit.prevent="submitSignForm">
        <h3>核验签收代理并提交整改代办回执</h3>
        <div class="ag-form-grid">
          <label class="create-field">
            <span>整改通知</span>
            <select v-model="form.notice_no" class="ag-input" data-testid="sign-notice" @change="onNoticeChange">
              <option v-for="n in board?.notices ?? []" :key="n.通知编号" :value="n.通知编号">{{ n.通知编号 }}（{{ n.责任范围 }}）- {{ n.整改事项 }}</option>
            </select>
          </label>
          <label class="create-field">
            <span>签收经办人</span>
            <input v-model="form.agent" class="ag-input" data-testid="sign-agent" placeholder="乙 / 丙" />
          </label>
          <fieldset class="create-field ag-grant-mode">
            <span>签收身份</span>
            <label><input v-model="grantMode" type="radio" value="grant" /> 代理人（凭授权委托）</label>
            <label><input v-model="grantMode" type="radio" value="self" /> 证照现行持有人本人</label>
          </fieldset>
          <label v-if="grantMode === 'grant'" class="create-field">
            <span>授权来源（委托编号）</span>
            <select v-model="form.grant_no" class="ag-input" data-testid="sign-grant">
              <option v-for="g in board?.grants ?? []" :key="g.委托编号" :value="g.委托编号">
                {{ g.委托编号 }}｜{{ g.委托人 }}→{{ g.代理人 }}｜授权{{ g.授权区域 }}｜{{ g.状态 }}
              </option>
            </select>
          </label>
          <label class="create-field">
            <span>签收渠道</span>
            <select v-model="form.channel" class="ag-input" data-testid="sign-channel">
              <option>现场设备</option>
              <option>纸单补交</option>
              <option>电脑端</option>
              <option>持有人本人办理</option>
            </select>
          </label>
          <label class="create-field">
            <span>设备标识</span>
            <input v-model="form.device_id" class="ag-input" data-testid="sign-device-id" placeholder="如 DEV-YI-FIELD-07" />
          </label>
          <label class="create-field">
            <span>设备名称</span>
            <input v-model="form.device_name" class="ag-input" data-testid="sign-device-name" placeholder="如 乙的现场签收终端" />
          </label>
          <label class="create-field">
            <span>幂等令牌 / 在途凭证（断线重开补交时填写）</span>
            <input v-model="form.token" class="ag-input mono" data-testid="sign-token" placeholder="SIGN-A19-YI-20261204-01" />
          </label>
          <label class="create-field">
            <span>纸单号</span>
            <input v-model="form.paper_no" class="ag-input mono" data-testid="sign-paper-no" placeholder="ZP-A19-20261204-01" />
          </label>
          <label class="create-field">
            <span>纸单实际经办时间</span>
            <input v-model="form.handled_at" class="ag-input mono" data-testid="sign-handled-at" placeholder="2026-12-04 09:40:00" />
          </label>
          <label class="create-field ag-field-full">
            <span>实际经办步骤（办了哪一步）</span>
            <textarea v-model="form.actual_step" class="ag-input" rows="2" data-testid="sign-step" placeholder="如：现场接收整改纸单，核对通知号与整改事项"></textarea>
          </label>
          <label class="create-field ag-check-field ag-field-full">
            <input v-model="form.write_off_paper" type="checkbox" data-testid="sign-writeoff" />
            <span>提交成功后同步核销关联纸单（纸单与回执通知号/时间一致时勾选）</span>
          </label>
        </div>

        <div class="ag-modal-actions">
          <button class="btn" type="button" data-testid="authority-preview" :disabled="signBusy" @click="previewAuthority">仅核验权限（不落库）</button>
          <button class="btn" type="button" @click="closeSign">关闭</button>
          <button class="btn primary" type="submit" data-testid="sign-submit" :disabled="signBusy">
            {{ signBusy ? '核验提交中…' : '核验并提交签收' }}
          </button>
        </div>

        <div v-if="previewMessage && !signResult" :class="['ag-banner', previewOk ? 'ok' : 'bad']" data-testid="authority-preview-result">
          {{ previewMessage }}
        </div>
        <div v-if="signResult" :class="['ag-banner', signResult.ok ? 'ok' : 'bad']" data-testid="sign-result">
          <strong>{{ signResult.ok ? '受理成功' : '拒绝受理' }}：</strong>{{ signResult.message }}
          <div v-if="signResult.idempotent" class="ag-sub">本次为幂等重放，返回的是原回执，未新增整改。</div>
          <div v-if="signResult.duplicate" class="ag-sub">该通知已有唯一有效经办人，未再启动新整改。</div>
        </div>
        <ul v-if="signChecks.length" class="ag-checks ag-checks-modal" data-testid="sign-checks">
          <li v-for="(c, i) in signChecks" :key="i" :class="c.ok ? 'chk-ok' : 'chk-bad'">
            {{ c.ok ? '✓' : '✗' }} <b>{{ c.label }}</b>：{{ c.detail }}
          </li>
        </ul>
      </form>
    </div>

    <footer class="page-foot">
      <span>数据来自后端 /api/agent 领域服务，与合规检查、证照管理共享同一 SQLite 仓库</span>
      <span v-if="board?.server_time">服务时间 {{ board.server_time }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  agentApi,
  type AuthorityCheck,
  type Board,
  type Followup,
  type NoticeView,
  type Receipt,
  type SignForm,
} from '@/api/agent'

type Tone = 'pass' | 'block' | 'info' | 'bad'

interface WalkResult {
  tone: Tone
  message: string
}

const WALK_STEPS = [
  { id: 'reopen', no: '1', title: '乙断线重开 A19 查结果', desc: '用在途签收令牌/回执号重开，返回同一笔在途回执，不新建整改。', button: '重开 A19 在途回执' },
  { id: 'backfill', no: '2', title: '乙凭纸单补交 A19', desc: '纸单留有通知号 A19 与实际经办时间 2026-12-04 09:40；凭甲出具的北区委托核验后完成回执。', button: '补交 A19 纸单签收' },
  { id: 'writeoff', no: '3', title: '乙核销 A19 纸单', desc: '电子回执与纸单通知号、实际经办时间核对一致后核销，消除乙的纸单核销义务。', button: '核销 A19 纸单' },
  { id: 'overreach', no: '4', title: '乙用南区委托尝试签 A20', desc: '甲的南区委托范围不含北区，且 A20 为北区通知——必须越权拒绝受理并留痕。', button: '越权尝试签 A20（南区委托）' },
  { id: 'duplicate', no: '5', title: '重复提交 / 换设备重开', desc: '同令牌重放幂等返回原回执；另一设备用新令牌提交已签 A19 时按唯一经办人规则拦截。', button: '验证幂等与重复拦截' },
  { id: 'takeover', no: '6', title: '丙在证照工作台办理接管', desc: '证照管理读取整改代办回执：回答乙是否还需核销纸单、丙凭哪一份事实启动后续整改。', button: '丙办理接管' },
  { id: 'bingA20', no: '7', title: '丙本人签收 A20 并补齐任务', desc: '交接生效后乙的旧委托不能新签 A20；丙作为现行持有人本人签收，再次接管生成 A20 整改任务。', button: '丙本人签收 A20 并刷新接管' },
] as const

const board = ref<Board | null>(null)
const loading = ref(false)
const loadError = ref('')
const busyKey = ref('')
const pageMessage = ref<{ ok: boolean; text: string } | null>(null)
const walkResults = ref<Record<string, WalkResult>>({})

const showSign = ref(false)
const signBusy = ref(false)
const grantMode = ref<'grant' | 'self'>('grant')
const signResult = ref<{ ok: boolean; message: string; idempotent?: boolean; duplicate?: boolean } | null>(null)
const signChecks = ref<AuthorityCheck[]>([])
const previewMessage = ref('')
const previewOk = ref(false)
const reopenKey = ref('SIGN-A19-YI-20261204-01')
const reopenResult = ref<{ ok: boolean; message: string; receipt?: Receipt } | null>(null)

const emptyForm = (): SignForm => ({
  notice_no: 'A19',
  agent: '乙',
  device_id: '',
  device_name: '',
  token: '',
  grant_no: 'WT-JIA-YI-BEI-2026',
  channel: '电脑端',
  actual_step: '',
  handled_at: '',
  paper_no: '',
  write_off_paper: false,
})
const form = ref<SignForm>(emptyForm())

const stats = computed(() => ({
  notices: board.value?.notices.length ?? 0,
  signed: board.value?.receipts.filter((r) => r.状态 === '已签收').length ?? 0,
  inflight: board.value?.receipts.filter((r) => r.状态 === '在途').length ?? 0,
  attempts: board.value?.attempts.length ?? 0,
  paperPending: board.value?.notices.filter((n) => n.paper_pending).length ?? 0,
  followups: board.value?.followups.length ?? 0,
}))

function statusBadge(status: string | null | undefined): string {
  const s = status ?? ''
  if (['已签收', '已确认', '有效', '已核销', '已接管', '已生效', '整改中'].includes(s)) return 'ok'
  if (['在途', '签收在途', '待接管', '待核销', '待启动', '待确认'].includes(s)) return 'warn'
  if (['未签收', '拒绝受理', '已拒绝', '已撤回'].includes(s)) return 'bad'
  return 'muted'
}

function regionBadge(region: string | null | undefined): string {
  return region === '北区' ? 'region-north' : region === '南区' ? 'region-south' : 'muted'
}

function resultIcon(tone: Tone | undefined): string {
  if (tone === 'pass') return '✓'
  if (tone === 'block') return '⛔'
  if (tone === 'bad') return '✗'
  return 'ℹ'
}

async function reload(): Promise<void> {
  loading.value = true
  loadError.value = ''
  try {
    board.value = await agentApi.board()
  } catch (error) {
    loadError.value = error instanceof Error ? error.message : '代办签收看板读取失败'
  } finally {
    loading.value = false
  }
}

async function resetScenario(): Promise<void> {
  busyKey.value = 'reset'
  pageMessage.value = null
  try {
    board.value = await agentApi.reset()
    walkResults.value = {}
    reopenResult.value = null
    pageMessage.value = { ok: true, text: '演练场景已重置：A19 恢复在途、A20 保持仅打开、甲→丙转交恢复待接管。' }
  } catch (error) {
    pageMessage.value = { ok: false, text: error instanceof Error ? error.message : '重置失败' }
  } finally {
    busyKey.value = ''
  }
}

function applyNoticePreset(noticeNo: string): void {
  if (noticeNo === 'A19') {
    form.value.agent = '乙'
    grantMode.value = 'grant'
    form.value.grant_no = 'WT-JIA-YI-BEI-2026'
    form.value.token = 'SIGN-A19-YI-20261204-01'
    form.value.handled_at = '2026-12-04 09:40:00'
    form.value.paper_no = 'ZP-A19-20261204-01'
    form.value.device_id = 'DEV-YI-FIELD-07'
    form.value.device_name = '乙的现场签收终端'
    form.value.channel = '纸单补交'
    form.value.actual_step = '现场接收A19整改纸单，核对通知号与整改事项后补交签收'
    form.value.write_off_paper = false
  } else {
    form.value.agent = '乙'
    grantMode.value = 'grant'
    form.value.grant_no = 'WT-JIA-YI-NAN-2025'
    form.value.token = ''
    form.value.handled_at = ''
    form.value.paper_no = ''
    form.value.device_id = 'DEV-YI-PC-01'
    form.value.device_name = '乙的办公电脑'
    form.value.channel = '电脑端'
    form.value.actual_step = ''
    form.value.write_off_paper = false
  }
  signResult.value = null
  signChecks.value = []
  previewMessage.value = ''
}

function openSign(noticeNo?: string): void {
  signResult.value = null
  signChecks.value = []
  previewMessage.value = ''
  if (noticeNo) {
    form.value = emptyForm()
    form.value.notice_no = noticeNo
    applyNoticePreset(noticeNo)
  } else {
    form.value = emptyForm()
    applyNoticePreset(form.value.notice_no)
  }
  showSign.value = true
}

function closeSign(): void {
  showSign.value = false
}

function onNoticeChange(): void {
  applyNoticePreset(form.value.notice_no)
}

async function previewAuthority(): Promise<void> {
  signBusy.value = true
  previewMessage.value = ''
  try {
    const grant = grantMode.value === 'self' ? null : form.value.grant_no
    const result = await agentApi.authority(form.value.notice_no, form.value.agent || '（空）', grant)
    signChecks.value = result.checks ?? []
    previewOk.value = result.ok
    previewMessage.value = result.message
  } catch (error) {
    previewOk.value = false
    previewMessage.value = error instanceof Error ? error.message : '权限核验失败'
  } finally {
    signBusy.value = false
  }
}

async function submitSignForm(): Promise<void> {
  signBusy.value = true
  signResult.value = null
  try {
    const payload: SignForm = {
      ...form.value,
      grant_no: grantMode.value === 'self' ? null : form.value.grant_no,
    }
    const result = await agentApi.submitSign(payload)
    signChecks.value = result.checks ?? []
    signResult.value = {
      ok: result.ok,
      message: result.message,
      idempotent: result.idempotent,
      duplicate: result.duplicate,
    }
    if (result.ok) await reload()
  } catch (error) {
    signResult.value = { ok: false, message: error instanceof Error ? error.message : '提交失败' }
  } finally {
    signBusy.value = false
  }
}

async function doReopen(): Promise<void> {
  const key = reopenKey.value.trim()
  if (!key) return
  try {
    reopenResult.value = await agentApi.receiptLookup(key)
  } catch (error) {
    reopenResult.value = { ok: false, message: error instanceof Error ? error.message : '重开查询失败' }
  }
}

async function quickRecordOpen(n: NoticeView): Promise<void> {
  pageMessage.value = null
  try {
    const result = await agentApi.recordOpen({
      notice_no: n.通知编号,
      agent: '乙',
      device_id: 'DEV-YI-PC-01',
      device_name: '乙的办公电脑',
    })
    pageMessage.value = { ok: result.ok, text: result.message }
    await reload()
  } catch (error) {
    pageMessage.value = { ok: false, text: error instanceof Error ? error.message : '打开记录失败' }
  }
}

async function quickWriteOff(n: NoticeView): Promise<void> {
  pageMessage.value = null
  try {
    const result = await agentApi.writeOffPaper(n.通知编号, '乙')
    pageMessage.value = { ok: result.ok, text: result.message }
    await reload()
  } catch (error) {
    pageMessage.value = { ok: false, text: error instanceof Error ? error.message : '纸单核销失败' }
  }
}

async function quickTakeover(transferId: number): Promise<void> {
  busyKey.value = 'takeover'
  pageMessage.value = null
  try {
    const result = await agentApi.takeover(transferId, '丙')
    pageMessage.value = { ok: result.ok, text: result.message }
    await reload()
  } catch (error) {
    pageMessage.value = { ok: false, text: error instanceof Error ? error.message : '接管失败' }
  } finally {
    busyKey.value = ''
  }
}

async function startTask(task: Followup): Promise<void> {
  pageMessage.value = null
  try {
    const result = await agentApi.startFollowup(task.id, task.责任人 || '丙')
    pageMessage.value = { ok: result.ok, text: result.message }
    await reload()
  } catch (error) {
    pageMessage.value = { ok: false, text: error instanceof Error ? error.message : '启动整改失败' }
  }
}

async function runWalk(id: string): Promise<void> {
  busyKey.value = id
  pageMessage.value = null
  try {
    if (id === 'reopen') {
      const result = await agentApi.receiptLookup('SIGN-A19-YI-20261204-01')
      walkResults.value[id] = {
        tone: result.ok ? 'info' : 'bad',
        message: result.message + (result.receipt ? `（令牌对应回执 ${result.receipt.回执编号}，状态「${result.receipt.状态}」）` : ''),
      }
    } else if (id === 'backfill') {
      const result = await agentApi.submitSign({
        notice_no: 'A19',
        agent: '乙',
        token: 'SIGN-A19-YI-20261204-01',
        grant_no: 'WT-JIA-YI-BEI-2026',
        device_id: 'DEV-YI-FIELD-07',
        device_name: '乙的现场签收终端',
        channel: '纸单补交',
        actual_step: '现场接收A19整改纸单，核对通知号与整改事项后补交签收',
        handled_at: '2026-12-04 09:40:00',
        paper_no: 'ZP-A19-20261204-01',
        write_off_paper: false,
      })
      walkResults.value[id] = { tone: result.ok ? 'pass' : 'bad', message: result.message }
      await reload()
    } else if (id === 'writeoff') {
      const result = await agentApi.writeOffPaper('A19', '乙')
      walkResults.value[id] = { tone: result.ok ? 'pass' : 'bad', message: result.message }
      await reload()
    } else if (id === 'overreach') {
      const result = await agentApi.submitSign({
        notice_no: 'A20',
        agent: '乙',
        grant_no: 'WT-JIA-YI-NAN-2025',
        device_id: 'DEV-YI-PC-01',
        device_name: '乙的办公电脑',
        channel: '电脑端',
      })
      walkResults.value[id] = result.ok
        ? { tone: 'bad', message: `异常：越权提交竟被受理：${result.message}` }
        : { tone: 'block', message: result.message }
      await reload()
    } else if (id === 'duplicate') {
      const replay = await agentApi.submitSign({
        notice_no: 'A19',
        agent: '乙',
        token: 'SIGN-A19-YI-20261204-01',
        grant_no: 'WT-JIA-YI-BEI-2026',
        channel: '纸单补交',
        handled_at: '2026-12-04 09:40:00',
        paper_no: 'ZP-A19-20261204-01',
      })
      const other = await agentApi.submitSign({
        notice_no: 'A19',
        agent: '乙',
        token: 'SIGN-A19-NEW-DEVICE-99',
        grant_no: 'WT-JIA-YI-BEI-2026',
        device_id: 'DEV-YI-NEW-TABLET',
        device_name: '乙的新平板',
        channel: '现场设备',
      })
      const ok = replay.ok && replay.idempotent === true && other.ok === false && other.duplicate === true
      walkResults.value[id] = {
        tone: ok ? 'block' : 'bad',
        message: `同令牌重放：${replay.message} ｜ 换设备新令牌：${other.message}`,
      }
      await reload()
    } else if (id === 'takeover') {
      const transferId = board.value?.transfers[0]?.id ?? 1
      const result = await agentApi.takeover(transferId, '丙')
      walkResults.value[id] = { tone: result.ok ? 'pass' : 'bad', message: result.message }
      await reload()
    } else if (id === 'bingA20') {
      const sign = await agentApi.submitSign({
        notice_no: 'A20',
        agent: '丙',
        device_id: 'DEV-BING-WORKBENCH',
        device_name: '丙的证照工作台',
        channel: '持有人本人办理',
        actual_step: '丙以现行证照持有人身份签收 A20，确认后续整改责任',
      })
      const transferId = board.value?.transfers[0]?.id ?? 1
      const take = await agentApi.takeover(transferId, '丙')
      walkResults.value[id] = {
        tone: sign.ok && take.ok ? 'pass' : 'bad',
        message: `${sign.message} ｜ ${take.message}`,
      }
      await reload()
    }
  } catch (error) {
    walkResults.value[id] = { tone: 'bad', message: error instanceof Error ? error.message : '演练步骤执行失败' }
  } finally {
    busyKey.value = ''
  }
}

onMounted(reload)
</script>

<style scoped>
.ag-page { display: flex; flex-direction: column; gap: 14px; }
.ag-head-actions { flex-wrap: wrap; }
.ag-panel { background: #fff; border: 1px solid var(--border); border-radius: 10px; padding: 14px 16px; }
.ag-panel h3 { margin: 0 0 6px; font-size: 15px; }
.ag-panel-desc { margin: 0 0 12px; color: var(--muted); font-size: 12.5px; line-height: 1.7; }
.ag-panel-note { margin: 10px 0 0; color: var(--muted); font-size: 12px; line-height: 1.7; }
.ag-sub { color: var(--muted); font-size: 11.5px; line-height: 1.6; }
.ag-wrap { white-space: normal; min-width: 160px; }
.mono { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 12px; }
.strong { font-weight: 700; }

.ag-banner { border-radius: 8px; padding: 10px 14px; font-size: 13px; line-height: 1.7; }
.ag-banner.ok { background: #e7f6ec; border: 1px solid #b7e0c4; color: #165c32; }
.ag-banner.bad { background: #fdecec; border: 1px solid #f3c2c2; color: #8a1c1c; }

.ag-guidance { background: linear-gradient(180deg, #f4f9f1, #fff); border: 1px solid var(--border); border-radius: 10px; padding: 16px; }
.ag-guidance h3 { margin: 0 0 8px; font-size: 15px; }
.ag-headline { margin: 0 0 12px; font-size: 13.5px; line-height: 1.9; font-weight: 600; }
.ag-role-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 10px; }
.ag-role-card { background: #fff; border: 1px solid var(--border); border-radius: 8px; padding: 12px; display: flex; flex-direction: column; gap: 8px; }
.ag-role-card.ag-role-bing { border-color: #9fc7a9; box-shadow: inset 3px 0 0 #2f7d4f; }
.ag-role-card header { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.ag-role-card p { margin: 0; font-size: 12.5px; line-height: 1.8; color: #334155; }
.ag-role-card footer { font-size: 12px; color: var(--muted); margin-top: auto; }
.ag-tag { display: inline-block; background: #eef3ea; color: #2f5d3a; border: 1px solid #cfdbd5; border-radius: 999px; padding: 2px 10px; font-size: 11.5px; white-space: nowrap; }
.ag-invariants { margin: 12px 0 0; padding-left: 20px; columns: 2; column-gap: 28px; }
.ag-invariants li { font-size: 12.5px; line-height: 1.9; break-inside: avoid; }

.ag-num-ok { color: #1f7a3d; }
.ag-num-warn { color: #b26a00; }
.ag-num-bad { color: #b42318; }

.ag-badge { display: inline-block; border-radius: 999px; padding: 1px 9px; font-size: 11.5px; line-height: 1.7; white-space: nowrap; border: 1px solid transparent; }
.ag-badge.ok { background: #e7f6ec; color: #165c32; border-color: #b7e0c4; }
.ag-badge.warn { background: #fff4e0; color: #8a5200; border-color: #f0d29a; }
.ag-badge.bad { background: #fdecec; color: #8a1c1c; border-color: #f3c2c2; }
.ag-badge.muted { background: #f1f3f5; color: #5b6770; border-color: #dde3e8; }
.ag-badge.region-north { background: #e8f0fe; color: #1a4fa0; border-color: #bcd2f5; }
.ag-badge.region-south { background: #f3ecfe; color: #5b2a9e; border-color: #d9c6f7; }

.ag-steps { display: grid; grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); gap: 10px; }
.ag-step { border: 1px solid var(--border); border-radius: 8px; padding: 12px; background: #fcfdfc; display: flex; flex-direction: column; gap: 8px; }
.ag-step-head { display: flex; align-items: center; gap: 8px; }
.ag-step-no { width: 22px; height: 22px; flex: 0 0 22px; border-radius: 50%; background: var(--brand); color: #fff; display: inline-grid; place-items: center; font-size: 12px; font-weight: 700; }
.ag-step strong { font-size: 13.5px; }
.ag-step p { margin: 0; font-size: 12px; color: var(--muted); line-height: 1.7; min-height: 40px; }
.ag-step-actions { margin-top: auto; }
.ag-step-result { display: flex; gap: 8px; align-items: flex-start; border-radius: 6px; padding: 8px 10px; font-size: 12px; line-height: 1.7; }
.ag-step-result.tone-pass { background: #e7f6ec; color: #165c32; }
.ag-step-result.tone-block { background: #fff4e0; color: #7a4a00; }
.ag-step-result.tone-info { background: #e8f0fe; color: #1a4fa0; }
.ag-step-result.tone-bad { background: #fdecec; color: #8a1c1c; }
.ag-result-icon { font-weight: 700; }

.ag-table th, .ag-table td { vertical-align: top; }
.ag-row-actions { flex-direction: column; align-items: flex-start; gap: 4px; }
.ag-link-warn { color: #b26a00; }

.ag-grid-2 { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1.15fr); gap: 14px; align-items: start; }
@media (max-width: 1100px) { .ag-grid-2 { grid-template-columns: 1fr; } .ag-invariants { columns: 1; } }

.ag-dl { display: grid; grid-template-columns: 84px 1fr; gap: 4px 10px; margin: 8px 0; font-size: 12.5px; }
.ag-dl dt { color: var(--muted); }
.ag-dl dd { margin: 0; line-height: 1.7; }
.ag-dl-cols { grid-template-columns: 96px 1fr; }

.ag-transfer-card { border: 1px solid var(--border); border-radius: 8px; padding: 12px; background: #fcfdfc; }
.ag-transfer-title { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.ag-actions-line { margin: 8px 0; }
.ag-facts { margin-top: 10px; border-top: 1px dashed var(--border); padding-top: 10px; }
.ag-facts h4, .ag-subhead { margin: 12px 0 6px; font-size: 13.5px; }
.ag-basis { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 6px; }
.ag-basis li { font-size: 12.5px; line-height: 1.7; background: #f4f9f1; border: 1px solid #dce9d2; border-radius: 6px; padding: 6px 10px; }
.ag-basis-ok { color: #165c32; }
.ag-fact-line { font-size: 12.5px; line-height: 1.8; margin: 8px 0 0; }
.ag-basis-cell { max-width: 320px; font-size: 12px; color: #334155; }

.ag-reopen-bar { display: flex; gap: 8px; margin-bottom: 10px; }
.ag-input { border: 1px solid var(--border); border-radius: 6px; padding: 7px 10px; font-size: 13px; width: 100%; background: #fff; color: #1f2937; }
.ag-reopen-bar .ag-input { flex: 1; }
.ag-reopen-detail { margin-top: 6px; font-size: 12.5px; }

.ag-receipt-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(380px, 1fr)); gap: 12px; }
.ag-receipt-card { border: 1px solid var(--border); border-radius: 8px; padding: 12px; background: #fcfdfc; }
.ag-receipt-card header { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 6px; }
.ag-events { list-style: none; margin: 10px 0 0; padding: 10px 0 0; border-top: 1px dashed var(--border); display: flex; flex-direction: column; gap: 6px; }
.ag-events li { font-size: 12px; line-height: 1.7; display: grid; grid-template-columns: 132px 64px 1fr; gap: 8px; align-items: baseline; }
.ag-event-time { color: var(--muted); font-family: ui-monospace, monospace; font-size: 11px; }
.ag-event-action { font-weight: 700; color: #2f5d3a; white-space: nowrap; }
.ag-event-detail { color: #334155; }
.ag-event-detail em { color: var(--muted); font-style: normal; }

.ag-checks-details summary { cursor: pointer; color: var(--brand); font-size: 12px; }
.ag-checks { list-style: none; margin: 8px 0 0; padding: 0; display: flex; flex-direction: column; gap: 4px; }
.ag-checks li { font-size: 12px; line-height: 1.7; border-radius: 6px; padding: 5px 9px; }
.ag-checks .chk-ok { background: #e7f6ec; color: #165c32; }
.ag-checks .chk-bad { background: #fdecec; color: #8a1c1c; }
.ag-checks-modal { max-height: 220px; overflow: auto; margin-top: 10px; }

.ag-sign-modal { width: min(760px, 100%); }
.ag-form-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 0 14px; }
.ag-form-grid .ag-field-full { grid-column: 1 / -1; }
.ag-grant-mode span { display: block; font-size: 12px; color: var(--muted); margin-bottom: 4px; }
.ag-grant-mode label { display: inline-flex; align-items: center; gap: 6px; font-size: 13px; margin-right: 14px; }
.ag-check-field { display: flex; align-items: center; gap: 8px; font-size: 12.5px; }
.ag-check-field input { width: auto; }
.ag-modal-actions { display: flex; justify-content: flex-end; gap: 8px; margin-top: 12px; flex-wrap: wrap; }

@media (max-width: 720px) {
  .ag-form-grid { grid-template-columns: 1fr; }
  .ag-events li { grid-template-columns: 1fr; gap: 2px; }
}
</style>
