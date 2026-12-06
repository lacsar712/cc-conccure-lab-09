/* 混凝土试块养护台 · 拆模编号（conccure-09：旁证门闩 + 配比快照） */
(function () {
  const api = "/api/demolds";
  const title = "拆模编号";

  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }

  function badgeHtml(row) {
    const ok = !!row.mix_verified;
    const cls = ok ? "ok" : "bad";
    return `<span class="badge ${cls}" title="${esc(row.mix_guard_reasons || "")}">${esc(row.mix_badge || (ok ? "链齐" : "无旁证链"))}</span>`;
  }

  function renderPreflight(g) {
    const box = document.getElementById("preflight-out");
    if (!g) { box.className = "muted"; box.textContent = "预检无结果。"; return; }
    const reasons = (g.reasons || []).map((r) => `<li>${esc(r)}</li>`).join("");
    box.className = "";
    box.innerHTML = `
      <div class="guard-box ${g.ok ? "ok" : "bad"}">
        <strong>预检结论：${g.ok ? "允许落号" : "拒绝落号（假绿不得刷出）"}</strong>
        <span class="muted"> · cast_no=${esc(g.cast_no || "")} ｜ 活配 ${esc(g.live_mix || "")} ｜ 正式票 ${esc(g.formal_mix || "—")} ｜ v${esc(g.version || "—")} ｜ ${esc(g.source || "—")} ｜ 旁证边 ${g.witnessed ? "有效" : "无"}</span>
        ${reasons ? `<ul>${reasons}</ul>` : ""}
      </div>`;
  }

  async function refresh() {
    const data = await CU.get(api);
    const rows = data.items || [];
    const el = document.getElementById("data-table");
    if (!rows.length) {
      el.innerHTML = '<p class="muted">暂无拆模记录。</p>';
    } else {
      el.innerHTML =
        '<table><thead><tr>' +
        "<th>拆模单号</th><th>浇筑单</th><th>标识码</th><th>状态</th><th>历史快照配比 / 修订票</th><th>旁证链徽标</th><th>说明</th>" +
        "</tr></thead><tbody>" +
        rows.map((r) => `<tr>
          <td><strong>${esc(r.demold_no)}</strong></td>
          <td>${esc(r.cast_no)}</td>
          <td>${esc(r.mark_code)}</td>
          <td>${esc(r.status)}</td>
          <td>${esc(r.mix_snapshot || "—")}${r.mix_revision_id ? ` <span class="muted">票#${esc(r.mix_revision_id)}</span>` : ""}</td>
          <td>${badgeHtml(r)}</td>
          <td class="muted">${esc(r.note || "")}</td>
        </tr>`).join("") +
        "</tbody></table>";
    }
    const sum = await CU.get(api + "/summary");
    document.getElementById("summary-box").textContent = JSON.stringify(sum, null, 2);
  }

  async function runPreflight() {
    const no = document.getElementById("preflight-cast").value.trim();
    if (!no) { CU.flash("请输入 cast_no", true); return; }
    const g = await CU.get("/api/demolds/preflight?cast_no=" + encodeURIComponent(no));
    renderPreflight(g);
  }

  function bind() {
    CU.wireChrome();
    document.getElementById("btn-refresh").onclick = () => refresh().catch((e) => CU.flash(e, true));
    document.getElementById("btn-preflight").onclick = () => runPreflight().catch((e) => CU.flash(e, true));
    document.getElementById("preflight-cast").addEventListener("keydown", (ev) => {
      if (ev.key === "Enter") runPreflight().catch((e) => CU.flash(e, true));
    });

    document.getElementById("action-form").onsubmit = async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      const body = {};
      fd.forEach((v, k) => { body[k] = v; });
      try {
        const item = await CU.post(api, body);
        CU.flash(`${title} ${item.item.demold_no} 已落号，快照配比 ${item.item.mix_snapshot || "—"}（修订票 #${item.item.mix_revision_id || "—"}）`, false);
        e.target.reset();
        document.getElementById("preflight-cast").value = body.cast_no || "";
        await refresh();
        try { await runPreflight(); } catch (_) {}
      } catch (ex) {
        CU.flash(ex, true);
        // 落号被旁证门闩拒绝：自动跑预检把红因展示在页面上
        if (body.cast_no) {
          document.getElementById("preflight-cast").value = body.cast_no;
          runPreflight().catch(() => {});
        }
      }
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
      try { await CU.boot(title); await refresh(); }
      catch (e) { CU.flash(e, true); }
    }, 50);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
