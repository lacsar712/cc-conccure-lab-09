/* 混凝土试块养护台 · 标养入池（conccure-09：池→拆模→浇筑→旁证集合 链徽标） */
(function () {
  const api = "/api/pools";
  const title = "标养入池";

  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }

  function badgeHtml(row) {
    const ok = !!row.mix_verified;
    const label = row.mix_badge || (ok ? "链齐" : "无假新配徽·旁证缺失");
    const cls = ok ? (String(label).indexOf("已旁证") >= 0 ? "ok" : "base") : "bad";
    return `<span class="badge ${cls}" title="${esc(row.mix_guard_reasons || "")}">${esc(label)}</span>`;
  }

  async function refresh() {
    const data = await CU.get(api);
    const rows = data.items || [];
    const el = document.getElementById("data-table");
    if (!rows.length) {
      el.innerHTML = '<p class="muted">暂无入池记录。</p>';
    } else {
      el.innerHTML =
        '<table><thead><tr>' +
        "<th>入池单号</th><th>拆模编号</th><th>池温 ℃</th><th>状态</th><th>配比链徽标（跨表联查）</th><th>快照配比</th><th>链上红因</th><th>说明</th>" +
        "</tr></thead><tbody>" +
        rows.map((r) => `<tr>
          <td><strong>${esc(r.pool_no)}</strong></td>
          <td>${esc(r.demold_no)}</td>
          <td>${esc(r.pool_c)}</td>
          <td>${esc(r.status)}</td>
          <td>${badgeHtml(r)}</td>
          <td>${esc(r.mix_snapshot || "—")}</td>
          <td class="muted">${esc(r.mix_guard_reasons || "")}</td>
          <td class="muted">${esc(r.note || "")}</td>
        </tr>`).join("") +
        "</tbody></table>";
    }
    const sum = await CU.get(api + "/summary");
    document.getElementById("summary-box").textContent = JSON.stringify(sum, null, 2);
  }

  async function runReconcile() {
    const box = document.getElementById("reconcile-out");
    const r = await CU.get("/api/mix/reconcile");
    const c = r.counts || {};
    box.innerHTML = `
      <div class="guard-box ${r.ok ? "ok" : "bad"}"><strong>账实对账：${r.ok ? "平" : "不平"}</strong>
        <span class="muted"> · casts=${c.casts ?? 0} 修订票=${c.revisions ?? 0} 旁证边=${c.edges ?? 0} 意图=${c.intents ?? 0} 影子票=${c.shadow_tickets ?? 0}</span>
      </div>` +
      (r.mismatches || []).map((m) =>
        `<div class="reject-item"><strong>${esc(m.code)}</strong> · ${esc(m.cast_no || "")} · ${esc(m.detail || "")}</div>`).join("") +
      (r.ok ? '<p class="muted">跨表联查一致：无孤儿边、无活配漂移、双轨影子账实相符。</p>' : "");
  }

  function bind() {
    CU.wireChrome();
    document.getElementById("btn-refresh").onclick = () => refresh().catch((e) => CU.flash(e, true));
    document.getElementById("btn-reconcile").onclick = () => runReconcile().catch((e) => CU.flash(e, true));

    document.getElementById("action-form").onsubmit = async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      const body = {};
      fd.forEach((v, k) => { body[k] = v; });
      try {
        await CU.post(api, body);
        CU.flash(title + "已写入", false);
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
      try { await CU.boot(title); await refresh(); runReconcile().catch(() => {}); }
      catch (e) { CU.flash(e, true); }
    }, 50);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
