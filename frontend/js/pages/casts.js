/* 混凝土试块养护台 · 试块浇筑（conccure-09 配比旁证域主页面） */
(function () {
  const api = "/api/casts";
  const title = "试块浇筑";
  let rowsByNo = {};
  let canWrite = true;

  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }

  function mixBadgeHtml(row) {
    const ok = !!row.mix_verified;
    const cls = ok ? (String(row.mix_badge || "").indexOf("已旁证") >= 0 ? "ok" : "base") : "bad";
    const tip = esc(row.mix_guard_reasons || "");
    return `<span class="badge ${cls}" title="${tip}">${esc(row.mix_badge || (ok ? "旁证链齐" : "旁证缺失"))}</span>`;
  }

  async function refresh() {
    const data = await CU.get(api);
    const rows = data.items || [];
    rowsByNo = {};
    rows.forEach((r) => { rowsByNo[r.cast_no] = r; });

    const sel = document.getElementById("mix-cast-no");
    const prev = sel.value;
    sel.innerHTML = rows.map((r) =>
      `<option value="${esc(r.cast_no)}">${esc(r.cast_no)} · ${esc(r.mix)}${r.mix_verified ? "" : "（无旁证）"}</option>`
    ).join("");
    if (prev && rowsByNo[prev]) sel.value = prev;
    syncExpected();

    const tableEl = document.getElementById("data-table");
    if (!rows.length) {
      tableEl.innerHTML = '<p class="muted">暂无浇筑记录，请先在下方“本工序建档写入”建档。</p>';
    } else {
      tableEl.innerHTML =
        '<table><thead><tr>' +
        "<th>浇筑单</th><th>活配比 / 版本</th><th>状态</th><th>配比旁证</th><th>备注</th><th>操作</th>" +
        "</tr></thead><tbody>" +
        rows.map((r) => `<tr>
          <td><strong>${esc(r.cast_no)}</strong></td>
          <td>${esc(r.mix)} <span class="muted">v${esc(r.mix_version ?? 1)}</span></td>
          <td>${esc(r.status)}</td>
          <td>${mixBadgeHtml(r)}</td>
          <td class="muted">${esc(r.note || "")}</td>
          <td><div class="row-actions">
            <button type="button" class="btn-mini" data-cast-act="detail" data-no="${esc(r.cast_no)}">详情/旁证</button>
            <button type="button" class="btn-mini btn-ghost" data-cast-act="edit" data-no="${esc(r.cast_no)}">改配</button>
          </div></td>
        </tr>`).join("") +
        "</tbody></table>";
    }

    const sum = await CU.get(api + "/summary");
    document.getElementById("summary-box").textContent = JSON.stringify(sum, null, 2);
  }

  function syncExpected() {
    const sel = document.getElementById("mix-cast-no");
    const row = rowsByNo[sel.value];
    const exp = document.getElementById("mix-expected");
    if (row && !exp.value) exp.value = row.mix;
    else if (row) exp.value = row.mix;
  }

  function renderDetail(d) {
    const g = d.mix_guard || {};
    const item = d.item || {};
    const reasons = (g.reasons || []).map((r) => `<li>${esc(r)}</li>`).join("");
    const revRows = (d.revisions || []).map((r) => `<tr>
        <td>v${esc(r.version)}</td><td>${esc(r.source)}</td><td><strong>${esc(r.mix)}</strong></td>
        <td>${esc(r.base_mix || "—")}</td>
        <td><span class="chip ${r.status === "active" ? "ok" : "muted"}">${esc(r.status)}</span></td>
        <td>${r.witness_edge_id ? "#" + esc(r.witness_edge_id) : "—"}</td>
        <td>${esc(r.actor || "")}</td><td class="muted">${esc(r.created_at || "")}</td>
      </tr>`).join("");
    const edgeRows = (d.witnesses || []).map((e) => `<tr>
        <td class="edge-hash">${esc(e.edge_no)}</td><td>${esc(e.mix)}</td>
        <td>${esc(e.witness_name)}</td><td>${esc(e.witness_ref)}</td>
        <td>${esc(e.witness_note || "")}</td>
        <td class="edge-hash">${esc((e.evidence_hash || "").slice(0, 16))}</td>
        <td>${esc(e.status)}</td><td>#${esc(e.revision_id || "")}</td>
      </tr>`).join("");
    const rej = (d.rejections || []).map((r) => `<div class="reject-item">
        <div><strong>拒因：</strong>${esc(r.reason)}</div>
        <div class="rj-meta">${esc(r.cast_no || "")} · 尝试新配 ${esc(r.attempted_mix || "")} · ${esc(r.actor || "")} · ${esc(r.created_at || "")}</div>
      </div>`).join("") || '<p class="muted">无拒因记录。</p>';

    document.getElementById("cast-detail").innerHTML = `
      <div class="guard-box ${g.ok ? "ok" : "bad"}">
        <strong>旁证门闩结论：${g.ok ? "通过（正式链齐套）" : "拒绝（假绿不得放行）"}</strong>
        <span class="muted"> · 活配 ${esc(g.live_mix || "")} ｜ 正式票 ${esc(g.formal_mix || "—")} ｜ v${esc(g.version || "—")} ｜ 来源 ${esc(g.source || "—")}</span>
        ${reasons ? `<ul>${reasons}</ul>` : ""}
      </div>
      <div class="detail-grid">
        <div><span class="k">cast_no</span>${esc(item.cast_no || "")}</div>
        <div><span class="k">当前活配</span>${esc(item.mix || "")}（mix_version=${esc(item.mix_version ?? 1)}）</div>
        <div><span class="k">状态</span>${esc(item.status || "")}</div>
        <div><span class="k">试块数</span>${esc(item.cubes ?? "")}</div>
      </div>
      <p class="subhead">修订票史（最新在前；旧配 archived 只读归档）</p>
      <div class="table-wrap"><table><thead><tr><th>版本</th><th>来源</th><th>配比</th><th>基准配</th><th>状态</th><th>挂边</th><th>操作人</th><th>时间</th></tr></thead>
      <tbody>${revRows || '<tr><td colspan="8" class="muted">暂无修订票</td></tr>'}</tbody></table></div>
      <p class="subhead">旁证附页 · 见证边（${(d.witnesses || []).length} 条）</p>
      <div class="table-wrap"><table><thead><tr><th>边号</th><th>所证配比</th><th>见证人</th><th>旁证凭据</th><th>说明</th><th>证据指纹</th><th>状态</th><th>修订票</th></tr></thead>
      <tbody>${edgeRows || '<tr><td colspan="8" class="muted">旁证边为空（无旁证新配不得进正式）</td></tr>'}</tbody></table></div>
      <p class="subhead">改配拒因留痕（${(d.rejections || []).length} 条）</p>${rej}`;
  }

  async function loadDetail(ref) {
    const url = "/api/casts/detail?cast_no=" + encodeURIComponent(ref);
    renderDetail(await CU.get(url));
  }

  async function runReconcile() {
    const box = document.getElementById("reconcile-out");
    const r = await CU.get("/api/mix/reconcile");
    const c = r.counts || {};
    box.innerHTML = `
      <div class="guard-box ${r.ok ? "ok" : "bad"}"><strong>账实对账：${r.ok ? "平（R1–R5 全部通过）" : "不平"}</strong>
        <span class="muted"> · casts=${c.casts ?? 0} 修订票=${c.revisions ?? 0} 旁证边=${c.edges ?? 0} 意图=${c.intents ?? 0} 影子票=${c.shadow_tickets ?? 0} 拒因=${c.rejections ?? 0}</span>
      </div>` +
      (r.mismatches || []).map((m) =>
        `<div class="reject-item"><strong>${esc(m.code)}</strong> · ${esc(m.cast_no || "")} · ${esc(m.detail || "")}</div>`).join("") +
      (r.ok ? '<p class="muted">边→票互挂同配、活配=活跃票、改配票必有有效边、乙路径双轨影子账实一致、拆模快照票一致。</p>' : "");
  }

  async function refreshIntents() {
    const data = await CU.get("/api/mix/intents");
    const items = data.items || [];
    const el = document.getElementById("intent-table");
    if (!items.length) { el.innerHTML = '<p class="muted">暂无改配意图。提交后此处展示 pending 意图与 book/reality 双轨影子票。</p>'; return; }
    el.innerHTML =
      '<table><thead><tr><th>意图号</th><th>浇筑单</th><th>基准 → 目标</th><th>意图携带旁证</th><th>状态</th><th>双轨影子票</th><th>操作</th></tr></thead><tbody>' +
      items.map((it) => {
        const tickets = (it.tickets || []).map((t) =>
          `<span class="track-chip ${esc(t.track)}">${esc(t.track)}·${esc(t.status)}${t.revision_id ? "#r" + esc(t.revision_id) : ""}·${esc((t.payload_hash || "").slice(0, 8))}</span>`
        ).join("");
        const wit = it.witness_name
          ? `${esc(it.witness_name)} / ${esc(it.witness_ref)}`
          : '<span class="muted">未携带（升正时补）</span>';
        const dis = it.status !== "pending" || !canWrite ? "disabled" : "";
        return `<tr>
          <td class="edge-hash">${esc(it.intent_no)}</td>
          <td>${esc(it.cast_no)}</td>
          <td>${esc(it.base_mix)} → <strong>${esc(it.target_mix)}</strong></td>
          <td>${wit}</td>
          <td><span class="intent-status ${esc(it.status)}">${esc(it.status)}${it.reject_reason ? " · " + esc(it.reject_reason) : ""}</span></td>
          <td>${tickets}</td>
          <td><div class="row-actions">
            <button type="button" class="btn-mini" data-intent-act="promote" data-id="${it.id}" ${dis}>升正</button>
            <button type="button" class="btn-mini btn-ghost" data-intent-act="wit" data-id="${it.id}" ${dis}>带证升正</button>
            <button type="button" class="btn-mini btn-ghost" data-intent-act="reject" data-id="${it.id}" ${dis}>驳回</button>
          </div></td>
        </tr>`;
      }).join("") + "</tbody></table>";
  }

  function bind() {
    CU.wireChrome();
    document.getElementById("btn-refresh").onclick = () => refresh().catch((e) => CU.flash(e, true));
    document.getElementById("mix-cast-no").onchange = syncExpected;

    // 列表行操作（事件委托）
    document.getElementById("data-table").addEventListener("click", async (e) => {
      const btn = e.target.closest("button[data-cast-act]");
      if (!btn) return;
      const no = btn.dataset.no;
      if (btn.dataset.castAct === "detail") {
        document.getElementById("detail-ref").value = no;
        try { await loadDetail(no); document.getElementById("cast-detail").scrollIntoView({ behavior: "smooth", block: "nearest" }); }
        catch (ex) { CU.flash(ex, true); }
      } else if (btn.dataset.castAct === "edit") {
        const sel = document.getElementById("mix-cast-no");
        sel.value = no;
        syncExpected();
        document.getElementById("mix-new").focus();
        document.getElementById("mix-change-form").scrollIntoView({ behavior: "smooth", block: "center" });
      }
    });

    // 甲路径改配
    document.getElementById("mix-change-form").onsubmit = async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      const body = {
        cast_no: String(fd.get("cast_no") || "").trim(),
        new_mix: String(fd.get("new_mix") || "").trim(),
        expected_mix: String(fd.get("expected_mix") || "").trim(),
        reason: String(fd.get("reason") || "").trim(),
        witness: {
          witness_name: String(fd.get("witness_name") || "").trim(),
          witness_ref: String(fd.get("witness_ref") || "").trim(),
          witness_note: String(fd.get("witness_note") || "").trim(),
        },
      };
      try {
        const res = await CU.post("/api/casts/mix-change", body);
        CU.flash(`改配成功：${res.item.mix}（mix_version v${res.item.mix_version}）已同事务写修订票并挂旁证边`, false);
        if (res.detail) renderDetail(res.detail);
        document.getElementById("mix-new").value = "";
        document.getElementById("mix-reason").value = "";
        await refresh();
      } catch (ex) {
        CU.flash(ex, true);
        // 旁证空/冲突被拒：拒因已落库，立刻把该单详情刷出来给工艺员看
        if (body.cast_no) {
          try { renderDetail(await CU.get("/api/casts/detail?cast_no=" + encodeURIComponent(body.cast_no))); } catch (_) {}
        }
        await refresh();
      }
    };

    // 详情查询
    const detailInput = document.getElementById("detail-ref");
    const detailBtn = document.getElementById("btn-detail");
    const doDetail = async () => {
      const ref = detailInput.value.trim();
      if (!ref) { CU.flash("请输入 cast_no 或 id", true); return; }
      try { await loadDetail(ref); } catch (ex) { CU.flash(ex, true); }
    };
    detailBtn.onclick = doDetail;
    detailInput.addEventListener("keydown", (ev) => { if (ev.key === "Enter") doDetail(); });

    document.getElementById("btn-reconcile").onclick = () => runReconcile().catch((e) => CU.flash(e, true));

    // 乙路径：提交意图
    document.getElementById("intent-form").onsubmit = async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      const body = {
        cast_no: String(fd.get("cast_no") || "").trim(),
        target_mix: String(fd.get("target_mix") || "").trim(),
        reason: String(fd.get("reason") || "").trim(),
        witness: {
          witness_name: String(fd.get("witness_name") || "").trim(),
          witness_ref: String(fd.get("witness_ref") || "").trim(),
        },
      };
      try {
        const out = await CU.post("/api/mix/intent", body);
        CU.flash(`意图 ${out.intent.intent_no} 已双写 book/reality 影子票（${out.tickets.length} 张），正式 casts 与旁证边零改`, false);
        document.getElementById("intent-target").value = "";
        document.getElementById("intent-reason").value = "";
        await refreshIntents();
      } catch (ex) { CU.flash(ex, true); }
    };

    // 意图行操作
    document.getElementById("intent-table").addEventListener("click", async (e) => {
      const btn = e.target.closest("button[data-intent-act]");
      if (!btn || btn.disabled) return;
      const id = btn.dataset.id;
      const act = btn.dataset.intentAct;
      try {
        if (act === "promote") {
          const res = await CU.post(`/api/mix/intents/${id}/promote`, {});
          CU.flash(`意图已升正：正式配切到 ${res.result.intent.target_mix}，旧配归档，影子票转 promoted`, false);
          if (res.result.detail) renderDetail(res.result.detail);
          await Promise.all([refreshIntents(), refresh()]);
        } else if (act === "reject") {
          await CU.post(`/api/mix/intents/${id}/reject`, { reason: "页面一键驳回" });
          CU.flash("意图已驳回，两轨影子票 void，正式零改", false);
          await refreshIntents();
        } else if (act === "wit") {
          document.getElementById("promote-id").value = id;
          document.getElementById("promote-name").focus();
          CU.flash(`已填入意图 id=${id}，请补齐见证人 + 旁证凭据后点“带旁证升正”`, false);
        }
      } catch (ex) { CU.flash(ex, true); await refreshIntents(); }
    });

    document.getElementById("promote-form").onsubmit = async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      const id = String(fd.get("promote-id") || "").trim();
      if (!id) { CU.flash("请填写要升正的意图 id", true); return; }
      const name = String(fd.get("witness_name") || "").trim();
      const ref = String(fd.get("witness_ref") || "").trim();
      const body = (name || ref) ? { witness: { witness_name: name, witness_ref: ref } } : {};
      try {
        const res = await CU.post(`/api/mix/intents/${id}/promote`, body);
        CU.flash(`带旁证升正成功：${res.result.intent.target_mix}`, false);
        if (res.result.detail) renderDetail(res.result.detail);
        document.getElementById("promote-name").value = "";
        document.getElementById("promote-ref").value = "";
        await Promise.all([refreshIntents(), refresh()]);
      } catch (ex) { CU.flash(ex, true); }
    };

    document.getElementById("reject-form").onsubmit = async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      const id = String(fd.get("reject-id") || "").trim();
      if (!id) { CU.flash("请填写要驳回的意图 id", true); return; }
      try {
        await CU.post(`/api/mix/intents/${id}/reject`, { reason: String(fd.get("reason") || "").trim() || "工艺撤单" });
        CU.flash(`意图 ${id} 已驳回，影子票 void`, false);
        document.getElementById("reject-reason").value = "";
        await refreshIntents();
      } catch (ex) { CU.flash(ex, true); }
    };

    // 通用建档写入
    document.getElementById("action-form").onsubmit = async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      const body = {};
      fd.forEach((v, k) => { body[k] = v; });
      try {
        await CU.post(api, body);
        CU.flash(title + "已建档（含原配基线票）", false);
        e.target.reset();
        await refresh();
      } catch (ex) { CU.flash(ex, true); }
    };

    document.getElementById("btn-cross").onclick = async () => {
      try {
        const ref = document.getElementById("cross-ref").value.trim();
        const out = await CU.get("/api/gate/snapshot?ref=" + encodeURIComponent(ref));
        document.getElementById("cross-out").textContent = JSON.stringify(out, null, 2);
        CU.renderReadiness(document.getElementById("readiness-box"), out.readiness);
      } catch (ex) { CU.flash(ex, true); }
    };
  }

  function start() {
    bind();
    setTimeout(async () => {
      try {
        await CU.boot(title);
        const me = await CU.get("/api/me").catch(() => null);
        canWrite = !me || !me.user || me.user.role === "dispatcher";
        await Promise.all([refresh(), refreshIntents()]);
        // 页面加载即给出门闩总览（不打扰）
        runReconcile().catch(() => {});
      } catch (e) { CU.flash(e, true); }
    }, 50);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
