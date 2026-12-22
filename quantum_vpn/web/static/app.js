/* Quantum VPN Telegram Mini App Controller */
(function () {
  const tg = window.Telegram && window.Telegram.WebApp ? window.Telegram.WebApp : null;
  if (tg) {
    tg.ready();
    tg.expand();
    try { tg.setHeaderColor("#050816"); tg.setBackgroundColor("#050816"); } catch (_) {}
  }

  const state = {
    me: null,
    plans: [],
    subs: [],
    subFilter: "active",
    guides: {},
    rules: "",
    core3d: null,
  };

  const faDigits = (val) => String(val).replace(/\d/g, (d) => "۰۱۲۳۴۵۶۷۸۹"[d]);
  const formatToman = (n) => `${faDigits(Number(n || 0).toLocaleString("en-US"))} تومان`;
  const esc = (s) => String(s || "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  function haptic(type = "light") {
    try {
      if (tg && tg.HapticFeedback) {
        if (type === "success" || type === "error" || type === "warning") tg.HapticFeedback.notificationOccurred(type);
        else tg.HapticFeedback.impactOccurred(type);
      }
    } catch (_) {}
  }

  function showToast(msg) {
    const el = document.getElementById("toast");
    el.textContent = msg;
    el.classList.remove("hidden");
    clearTimeout(el._timer);
    el._timer = setTimeout(() => el.classList.add("hidden"), 2800);
  }

  async function api(path, opts = {}) {
    const headers = Object.assign({}, opts.headers || {});
    if (tg && tg.initData) headers["X-Telegram-Init-Data"] = tg.initData;
    if (opts.json !== undefined) {
      headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(opts.json);
      delete opts.json;
    }
    const resp = await fetch(path, { ...opts, headers });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) throw new Error(data.detail || "خطا در ارتباط با سرور");
    return data;
  }

  function openModal(title, html) {
    document.getElementById("modal-title").textContent = title;
    document.getElementById("modal-body").innerHTML = html;
    document.getElementById("modal-backdrop").classList.remove("hidden");
  }
  function closeModal() {
    document.getElementById("modal-backdrop").classList.add("hidden");
  }
  document.getElementById("modal-close").onclick = closeModal;
  document.getElementById("modal-backdrop").onclick = (e) => { if (e.target.id === "modal-backdrop") closeModal(); };

  function switchTab(tab) {
    haptic("light");
    document.querySelectorAll(".tab-panel").forEach((el) => el.classList.remove("active"));
    document.querySelectorAll(".nav-btn").forEach((el) => el.classList.remove("active"));
    const panel = document.getElementById(`tab-${tab}`);
    if (panel) panel.classList.add("active");
    const btn = document.querySelector(`.nav-btn[data-tab="${tab}"]`);
    if (btn) btn.classList.add("active");

    if (tab === "shop") loadPlans();
    if (tab === "subs") loadSubs();
    if (tab === "wallet") loadWalletAndReferral();
    if (tab === "support") loadGuidesAndTickets();
    if (tab === "admin") loadAdmin();
  }

  document.querySelectorAll(".nav-btn").forEach((b) => (b.onclick = () => switchTab(b.dataset.tab)));
  document.querySelectorAll("[data-nav]").forEach((b) => (b.onclick = () => switchTab(b.dataset.nav)));

  async function loadMe() {
    const me = await api("/api/me");
    state.me = me;
    document.getElementById("network-badge").textContent = me.network_badge;
    document.getElementById("loyalty-pill").textContent = me.loyalty_label;
    document.getElementById("balance-pill").textContent = formatToman(me.balance);
    document.getElementById("hero-greeting").textContent = `سلام ${me.first_name} عزیز!`;
    document.getElementById("hero-sub").textContent = me.network_banner;
    document.getElementById("kpi-active-subs").textContent = faDigits(me.active_subs_count);
    document.getElementById("kpi-balance").textContent = faDigits(me.balance.toLocaleString("en-US"));

    if (state.core3d) state.core3d.setMode(me.active_subs_count > 0 ? "active" : "idle");
    document.getElementById("hero-status-chip").textContent =
      me.active_subs_count > 0
        ? `🟢 ${faDigits(me.active_subs_count)} اشتراک کوانتومی فعال`
        : "⚡ آماده اتصال به شبکه کوانتوم";

    document.getElementById("test-account-banner").classList.toggle("hidden", me.test_used || !me.test_enabled);
    document.getElementById("nav-admin-btn").classList.toggle("hidden", !me.is_admin);
  }

  async function loadStatus() {
    const data = await api("/api/status");
    const el = document.getElementById("operator-health-list");
    el.innerHTML = data.operators
      .map(
        (o) => `
      <div class="op-card glass">
        <div class="op-top">
          <span>${esc(o.label.split("(")[0])}</span>
          <span class="pill ${o.score >= 80 ? "pill-green" : "pill-red"}">${faDigits(o.score)}٪</span>
        </div>
        <div class="op-bar"><div class="op-fill" style="width:${o.score}%"></div></div>
        <div class="op-tip">${esc(o.status_label)}</div>
      </div>`
      )
      .join("");
  }

  document.getElementById("btn-refresh-status").onclick = () => { haptic(); loadStatus(); showToast("وضعیت به‌روزرسانی شد"); };

  document.getElementById("btn-claim-test").onclick = async () => {
    haptic("medium");
    try {
      const res = await api("/api/test-account", { method: "POST" });
      haptic("success");
      showToast("اکانت تست شما آماده شد! 🎉");
      await loadMe();
      switchTab("subs");
      openModal(
        "🧪 اکانت تست رایگان آماده است!",
        `<p class="muted">لینک اشتراک زیر را کپی کنید یا در اپلیکیشن خود وارد نمایید:</p>
         <div class="copy-box"><code>${esc(res.subscription.sub_link)}</code>
         <button class="btn btn-sm btn-success" onclick="navigator.clipboard.writeText('${esc(res.subscription.sub_link)}')">کپی</button></div>`
      );
    } catch (e) {
      haptic("error");
      showToast(e.message);
    }
  };

  /* SHOP */
  async function loadPlans(operator = "") {
    const data = await api(`/api/plans${operator ? `?operator=${encodeURIComponent(operator)}` : ""}`);
    state.plans = data.plans;
    const container = document.getElementById("plans-list");
    container.innerHTML = data.plans
      .map((p) => {
        const vol = p.traffic_gb === 0 ? "نامحدود" : `${faDigits(p.traffic_gb)} گیگابایت`;
        return `
        <div class="plan-card glass tilt-card ${p.is_featured ? "featured" : ""}">
          <div class="plan-header">
            <div class="plan-title">${p.is_featured ? "⭐ " : ""}${esc(p.title)}</div>
            <div class="plan-price">${formatToman(p.price)}</div>
          </div>
          <div class="plan-meta">
            <span class="meta-tag">📦 ${vol}</span>
            <span class="meta-tag">⏳ ${faDigits(p.days)} روز</span>
            <span class="meta-tag">📱 ${faDigits(p.max_devices)} دستگاه</span>
          </div>
          <div class="plan-desc">${esc(p.description)}</div>
          <button class="btn btn-primary btn-block" onclick="window._openCheckout(${p.id}, 0)">انتخاب و خرید ⚡</button>
        </div>`;
      })
      .join("");
  }

  document.querySelectorAll("#operator-filter-chips .chip").forEach((c) => {
    c.onclick = () => {
      document.querySelectorAll("#operator-filter-chips .chip").forEach((x) => x.classList.remove("active"));
      c.classList.add("active");
      haptic();
      loadPlans(c.dataset.op);
    };
  });

  window._openCheckout = async function (planId, subId = 0) {
    haptic("medium");
    const plan = state.plans.find((p) => p.id === planId) || (await api("/api/plans")).plans.find((p) => p.id === planId);
    if (!plan) return;
    const cardsData = await api("/api/cards");
    const card = cardsData.cards[0];

    openModal(
      subId ? "🔄 تمدید اشتراک" : "⚡ تکمیل خرید اشتراک",
      `
      <div class="glass-card glass" style="margin-bottom:12px">
        <div style="font-weight:800;margin-bottom:6px">${esc(plan.title)}</div>
        <div class="muted" style="margin-bottom:6px">🌍 <b>لوکیشن:</b> فنلاند 🇫🇮 • 🤖 <b>پشتیبانی از هوش مصنوعی (AI):</b> دارد ✅</div>
        <div class="muted">مبلغ پایه: <b>${formatToman(plan.price)}</b> • موجودی کیف پول: <b>${formatToman(state.me.balance)}</b></div>
      </div>
      <input id="chk-discount" class="input" placeholder="کد تخفیف (اختیاری)" />
      <div id="chk-disc-msg" class="muted" style="margin-bottom:10px"></div>
      <div style="display:flex;gap:8px;margin-bottom:12px">
        <button id="chk-pay-wallet" class="btn btn-success" style="flex:1">💎 پرداخت با کیف پول</button>
        <button id="chk-pay-gw" class="btn btn-primary" style="flex:1">🏦 درگاه آنلاین</button>
      </div>
      ${
        card
          ? `<div class="divider"></div>
             <div style="font-weight:700;margin-bottom:6px">💳 پرداخت کارت‌به‌کارت</div>
             <div class="muted" style="margin-bottom:8px">
               شماره کارت: <code>${esc(card.card_number)}</code> (${esc(card.holder_name)} • ${esc(card.bank_name)})
             </div>
             <input id="chk-receipt" type="file" accept="image/*" class="input" />
             <button id="chk-pay-card" class="btn btn-subtle btn-block">📸 ثبت سفارش و ارسال فیش</button>`
          : ""
      }
      `
    );

    const createOrderNow = async (useWallet) => {
      const code = document.getElementById("chk-discount").value.trim() || null;
      return api("/api/orders", {
        method: "POST",
        json: {
          order_type: subId ? "renew" : "new",
          plan_id: plan.id,
          subscription_id: subId || null,
          discount_code: code,
          use_wallet: useWallet,
        },
      });
    };

    document.getElementById("chk-pay-wallet").onclick = async () => {
      try {
        const order = await createOrderNow(true);
        await api(`/api/orders/${order.id}/pay-wallet`, { method: "POST" });
        haptic("success");
        closeModal();
        showToast("پرداخت موفق! اشتراک فعال شد 🎉");
        await loadMe();
        switchTab("subs");
      } catch (e) {
        haptic("error");
        showToast(e.message);
      }
    };

    document.getElementById("chk-pay-gw").onclick = async () => {
      try {
        const order = await createOrderNow(false);
        const gw = await api(`/api/orders/${order.id}/pay-gateway`, { method: "POST" });
        haptic("success");
        closeModal();
        if (tg && tg.openLink) tg.openLink(gw.pay_url);
        else window.open(gw.pay_url, "_blank");
      } catch (e) {
        haptic("error");
        showToast(e.message);
      }
    };

    const cardBtn = document.getElementById("chk-pay-card");
    if (cardBtn) {
      cardBtn.onclick = async () => {
        const file = document.getElementById("chk-receipt").files[0];
        if (!file) return showToast("لطفاً ابتدا تصویر فیش واریزی را انتخاب کنید");
        try {
          const order = await createOrderNow(false);
          const fd = new FormData();
          fd.append("receipt", file);
          await api(`/api/orders/${order.id}/submit-card`, { method: "POST", body: fd });
          haptic("success");
          closeModal();
          showToast("فیش ثبت شد! پس از تایید ادمین اشتراک فعال می‌شود ✅");
        } catch (e) {
          haptic("error");
          showToast(e.message);
        }
      };
    }
  };

  /* SUBSCRIPTIONS */
  async function loadSubs() {
    const data = await api("/api/subscriptions");
    state.subs = data.subscriptions;
    renderSubs();
  }

  function renderSubs() {
    const list = state.subs.filter((s) => (state.subFilter === "active" ? s.status === "active" : s.status !== "active"));
    const el = document.getElementById("subs-list");
    if (!list.length) {
      el.innerHTML = `<div class="glass-card glass" style="text-align:center">
        <p class="muted">اشتراکی در این بخش یافت نشد.</p>
        <button class="btn btn-primary" onclick="document.querySelector('[data-tab=shop]').click()">خرید اشتراک جدید ⚡</button>
      </div>`;
      return;
    }
    el.innerHTML = list
      .map((s) => {
        const r = 27;
        const c = 2 * Math.PI * r;
        const offset = c - (c * Math.min(100, s.usage_percent)) / 100;
        const stroke = s.usage_percent > 85 ? "#f43f5e" : "#38bdf8";
        return `
        <div class="sub-card glass tilt-card">
          <div class="sub-row">
            <div class="gauge-wrap">
              <svg viewBox="0 0 68 68">
                <circle cx="34" cy="34" r="${r}" stroke="rgba(255,255,255,0.1)" stroke-width="6" fill="none"/>
                <circle cx="34" cy="34" r="${r}" stroke="${stroke}" stroke-width="6" fill="none"
                        stroke-linecap="round" stroke-dasharray="${c}" stroke-dashoffset="${offset}"/>
              </svg>
              <div class="gauge-pct">${faDigits(s.usage_percent)}٪</div>
            </div>
            <div class="sub-info">
              <div class="sub-name">${s.status === "active" ? "🟢" : "🔴"} ${esc(s.name)}</div>
              <div class="sub-meta">انقضا: ${esc(s.expire_jalali)} (${faDigits(s.days_left)} روز)</div>
              ${s.warning ? `<div style="color:#fbbf24;font-size:11px;margin-top:4px">⚠️ ${esc(s.warning)}</div>` : ""}
            </div>
          </div>
          <div class="copy-box" style="margin-top:12px">
            <code>${esc(s.sub_link)}</code>
            <button class="btn btn-sm btn-success" onclick="window._copyText('${esc(s.sub_link)}')">کپی</button>
          </div>
          <div class="sub-actions">
            <button class="btn btn-sm btn-primary" onclick="window._showQR(${s.id}, '${esc(s.name)}')">📲 QR</button>
            <button class="btn btn-sm btn-success" onclick="window._openRenew(${s.id})">🔄 تمدید</button>
            <button class="btn btn-sm btn-subtle" onclick="window._regenSub(${s.id})">🔑 تغییر لینک</button>
          </div>
        </div>`;
      })
      .join("");
  }

  document.querySelectorAll(".seg-btn").forEach((b) => {
    b.onclick = () => {
      document.querySelectorAll(".seg-btn").forEach((x) => x.classList.remove("active"));
      b.classList.add("active");
      state.subFilter = b.dataset.subfilter;
      haptic();
      renderSubs();
    };
  });

  window._copyText = (txt) => {
    navigator.clipboard.writeText(txt).then(() => { haptic("success"); showToast("در کلیپ‌بورد کپی شد ✅"); });
  };
  window._showQR = (id, name) => {
    openModal(`📲 QR Code • ${name}`, `<img class="qr-img" src="/api/subscriptions/${id}/qr" alt="QR"/>`);
  };
  window._openRenew = async (subId) => {
    if (!state.plans.length) await loadPlans();
    if (!state.plans.length) return showToast("پلن فعالی یافت نشد");
    window._openCheckout(state.plans[0].id, subId);
  };
  window._regenSub = async (subId) => {
    try {
      await api(`/api/subscriptions/${subId}/regenerate`, { method: "POST" });
      haptic("success");
      showToast("لینک جدید ساخته شد 🔑");
      loadSubs();
    } catch (e) { showToast(e.message); }
  };

  /* WALLET & REFERRAL */
  async function loadWalletAndReferral() {
    await loadMe();
    document.getElementById("wallet-balance-big").textContent = formatToman(state.me.balance);
    document.getElementById("wallet-tier-badge").textContent = state.me.loyalty_label;

    const [txData, refData] = await Promise.all([api("/api/wallet/transactions"), api("/api/referral")]);
    document.getElementById("ref-desc").textContent = `با هر خرید دوستانتان ${faDigits(refData.stats.rate_percent)}٪ پورسانت آنی بگیرید!`;
    document.getElementById("ref-invited").textContent = faDigits(refData.stats.invited_count);
    document.getElementById("ref-orders").textContent = faDigits(refData.stats.orders_count);
    document.getElementById("ref-earned").textContent = faDigits(refData.stats.total_earned.toLocaleString("en-US"));
    document.getElementById("ref-link-code").textContent = refData.invite_link;
    document.getElementById("btn-copy-ref").onclick = () => window._copyText(refData.invite_link);

    const listEl = document.getElementById("wallet-tx-list");
    listEl.innerHTML = txData.transactions.length
      ? txData.transactions
          .map(
            (tx) => `
          <div class="glass-card glass" style="margin:0;display:flex;justify-content:space-between;align-items:center">
            <div>
              <div style="font-weight:700;font-size:13px">${esc(tx.description)}</div>
              <div class="muted">${esc(tx.created_jalali)}</div>
            </div>
            <div style="font-weight:800;color:${tx.amount >= 0 ? "#6ee7b7" : "#fda4af"}">
              ${tx.amount >= 0 ? "+" : "-"}${formatToman(Math.abs(tx.amount))}
            </div>
          </div>`
          )
          .join("")
      : `<div class="glass-card glass muted">هنوز تراکنشی ثبت نشده است.</div>`;
  }

  document.getElementById("btn-open-gift").onclick = () => {
    openModal(
      "🎁 فعال‌سازی کارت هدیه",
      `<input id="gift-code-in" class="input" placeholder="مثلاً QV-AB12CD34" />
       <button id="gift-submit" class="btn btn-success btn-block">اعمال کد هدیه</button>`
    );
    document.getElementById("gift-submit").onclick = async () => {
      try {
        const res = await api("/api/gift-cards/redeem", {
          method: "POST",
          json: { code: document.getElementById("gift-code-in").value.trim() },
        });
        haptic("success");
        closeModal();
        showToast(res.message);
        loadWalletAndReferral();
      } catch (e) { haptic("error"); showToast(e.message); }
    };
  };

  document.getElementById("btn-open-topup").onclick = () => {
    openModal(
      "💳 شارژ کیف پول",
      `<input id="topup-amt-in" type="number" class="input" value="200000" placeholder="مبلغ به تومان" />
       <button id="topup-gw-btn" class="btn btn-success btn-block">🏦 پرداخت آنلاین با درگاه</button>`
    );
    document.getElementById("topup-gw-btn").onclick = async () => {
      const amt = parseInt(document.getElementById("topup-amt-in").value, 10);
      try {
        const order = await api("/api/orders", { method: "POST", json: { order_type: "topup", topup_amount: amt } });
        const gw = await api(`/api/orders/${order.id}/pay-gateway`, { method: "POST" });
        closeModal();
        if (tg && tg.openLink) tg.openLink(gw.pay_url);
        else window.open(gw.pay_url, "_blank");
      } catch (e) { showToast(e.message); }
    };
  };

  /* GUIDES & SUPPORT */
  async function loadGuidesAndTickets() {
    const [gData, tData] = await Promise.all([api("/api/guides"), api("/api/tickets")]);
    state.guides = gData.guides;
    state.rules = gData.rules;
    renderGuide("android");
    document.getElementById("rules-content").textContent = state.rules;

    const el = document.getElementById("tickets-list");
    el.innerHTML = tData.tickets.length
      ? tData.tickets
          .map(
            (t) => `
          <div class="glass-card glass" style="margin:0">
            <div style="display:flex;justify-content:space-between;font-weight:700">
              <span>#${faDigits(t.id)} • ${esc(t.subject)}</span>
              <span class="pill pill-cyan">${esc(t.status)}</span>
            </div>
            <div class="muted" style="margin-top:6px">${esc(t.messages.length ? t.messages[t.messages.length - 1].text : "")}</div>
          </div>`
          )
          .join("")
      : `<div class="glass-card glass muted">هنوز تیکتی ثبت نکرده‌اید.</div>`;
  }

  function renderGuide(os) {
    const g = state.guides[os] || Object.values(state.guides)[0];
    if (!g) return;
    document.getElementById("guide-card").innerHTML = `
      <div style="font-weight:800;margin-bottom:6px">${esc(g.title)}</div>
      <div class="pill pill-violet" style="display:inline-block;margin-bottom:10px">${esc(g.apps)}</div>
      <div class="muted pre-line">${g.steps}</div>`;
  }

  document.querySelectorAll("#guide-os-chips .chip").forEach((c) => {
    c.onclick = () => {
      document.querySelectorAll("#guide-os-chips .chip").forEach((x) => x.classList.remove("active"));
      c.classList.add("active");
      haptic();
      renderGuide(c.dataset.os);
    };
  });

  document.getElementById("btn-new-ticket").onclick = () => {
    openModal(
      "✉️ ثبت تیکت پشتیبانی",
      `<input id="tkt-subj" class="input" placeholder="موضوع تیکت" />
       <textarea id="tkt-body" class="input" rows="4" placeholder="توضیحات کامل..."></textarea>
       <button id="tkt-send" class="btn btn-success btn-block">ارسال تیکت</button>`
    );
    document.getElementById("tkt-send").onclick = async () => {
      try {
        await api("/api/tickets", {
          method: "POST",
          json: {
            subject: document.getElementById("tkt-subj").value.trim(),
            text: document.getElementById("tkt-body").value.trim(),
          },
        });
        haptic("success");
        closeModal();
        showToast("تیکت با موفقیت ثبت شد ✅");
        loadGuidesAndTickets();
      } catch (e) { showToast(e.message); }
    };
  };

  /* ADMIN DASHBOARD */
  async function loadAdmin() {
    if (!state.me || !state.me.is_admin) return;
    const [st, pays, discs, logs] = await Promise.all([
      api("/api/admin/stats"),
      api("/api/admin/payments/pending"),
      api("/api/admin/discounts"),
      api("/api/admin/audit-logs"),
    ]);

    document.getElementById("admin-kpi-grid").innerHTML = `
      <div class="kpi-card glass"><span class="kpi-icon">👥</span><div class="kpi-val">${faDigits(st.total_users)}</div><div class="kpi-lbl">کل کاربران</div></div>
      <div class="kpi-card glass"><span class="kpi-icon">🛰️</span><div class="kpi-val">${faDigits(st.active_subs)}</div><div class="kpi-lbl">اشتراک فعال</div></div>
      <div class="kpi-card glass"><span class="kpi-icon">💰</span><div class="kpi-val">${faDigits(st.revenue_total.toLocaleString("en-US"))}</div><div class="kpi-lbl">فروش کل</div></div>
    `;

    document.getElementById("admin-pending-payments").innerHTML = pays.payments.length
      ? pays.payments
          .map(
            (p) => `
          <div class="glass-card glass" style="margin:0">
            <div style="font-weight:700">فیش #${faDigits(p.id)} • ${formatToman(p.amount)}</div>
            <div class="muted">کاربر ${p.user_id} | سفارش #${p.order_id} | ${esc(p.created_jalali)}</div>
            <div style="display:flex;gap:8px;margin-top:10px">
              <button class="btn btn-sm btn-success" style="flex:1" onclick="window._admApprove(${p.id})">✅ تایید</button>
              <button class="btn btn-sm btn-danger" style="flex:1" onclick="window._admReject(${p.id})">❌ رد</button>
            </div>
          </div>`
          )
          .join("")
      : `<div class="glass-card glass muted">✅ هیچ فیشی در صف انتظار نیست.</div>`;

    document.getElementById("admin-discounts-list").innerHTML = discs.discounts.length
      ? discs.discounts
          .slice(0, 10)
          .map(
            (d) => `
          <div class="glass-card glass" style="margin:0;display:flex;justify-content:space-between;align-items:center">
            <div>
              <strong><code>${esc(d.code)}</code></strong>
              <span class="pill ${d.is_active ? "pill-green" : "pill-red"}">${d.is_active ? "فعال" : "پایان"}</span>
              <div class="muted">مقدار: ${d.value}${d.kind === "percent" ? "٪" : " تومان"} • مصرف: ${d.used_count}/${d.max_uses || "∞"}</div>
            </div>
            ${d.is_active ? `<button class="btn btn-sm btn-danger" onclick="window._admEndDisc(${d.id})">توقف</button>` : ""}
          </div>`
          )
          .join("")
      : `<div class="glass-card glass muted">کد تخفیفی ثبت نشده است.</div>`;

    document.getElementById("admin-logs-list").innerHTML = logs.logs
      .slice(0, 12)
      .map(
        (l) => `
      <div class="glass-card glass" style="margin:0;padding:10px 14px">
        <div style="font-size:12px;font-weight:700"><code>${esc(l.action)}</code> • ${esc(l.actor_role)}:${l.actor_id || "-"}</div>
        <div class="muted">${esc(l.created_jalali)}</div>
      </div>`
      )
      .join("");
  }

  document.getElementById("btn-refresh-admin").onclick = () => { haptic(); loadAdmin(); };
  window._admApprove = async (id) => {
    try { await api(`/api/admin/payments/${id}/approve`, { method: "POST" }); haptic("success"); showToast("فیش تایید شد ✅"); loadAdmin(); }
    catch (e) { showToast(e.message); }
  };
  window._admReject = async (id) => {
    try { await api(`/api/admin/payments/${id}/reject`, { method: "POST", json: { reason: "رد شده توسط ادمین" } }); haptic("warning"); showToast("فیش رد شد"); loadAdmin(); }
    catch (e) { showToast(e.message); }
  };
  window._admEndDisc = async (id) => {
    try { await api(`/api/admin/discounts/${id}/end`, { method: "POST" }); haptic("warning"); showToast("کد تخفیف متوقف شد"); loadAdmin(); }
    catch (e) { showToast(e.message); }
  };
  document.getElementById("btn-admin-new-disc").onclick = () => {
    openModal(
      "➕ ساخت کد تخفیف جدید",
      `<input id="ad-code" class="input" placeholder="کد (مثلاً QUANTUM20)" />
       <input id="ad-val" type="number" class="input" value="20" placeholder="درصد تخفیف" />
       <input id="ad-max" type="number" class="input" value="20" placeholder="سقف تعداد کاربر" />
       <input id="ad-hrs" type="number" class="input" value="48" placeholder="اعتبار به ساعت" />
       <button id="ad-create" class="btn btn-success btn-block">ساخت کد تخفیف</button>`
    );
    document.getElementById("ad-create").onclick = async () => {
      try {
        await api("/api/admin/discounts", {
          method: "POST",
          json: {
            code: document.getElementById("ad-code").value.trim(),
            kind: "percent",
            value: parseInt(document.getElementById("ad-val").value, 10),
            max_uses: parseInt(document.getElementById("ad-max").value, 10) || null,
            duration_hours: parseInt(document.getElementById("ad-hrs").value, 10) || null,
          },
        });
        haptic("success");
        closeModal();
        showToast("کد تخفیف ساخته شد ✅");
        loadAdmin();
      } catch (e) { showToast(e.message); }
    };
  };

  /* BOOT */
  async function boot() {
    const canvas = document.getElementById("quantum-canvas");
    if (canvas && window.QuantumCore3D) state.core3d = new window.QuantumCore3D(canvas);
    try {
      await loadMe();
      await loadStatus();
    } catch (e) {
      document.getElementById("hero-greeting").textContent = "کوانتوم وی‌پی‌ان";
      document.getElementById("hero-sub").textContent = "لطفاً این مینی‌اپ را از داخل ربات تلگرام باز کنید.";
      showToast(e.message);
    }
  }
  boot();
})();
