"use strict";

// Nginx يمرر /api إلى الخادم. لتشغيل الواجهة بشكل مستقل ضع عنوان الخادم كاملاً هنا
const API_BASE = "/api";
const CURRENCY = "SAR";
const PAGE_SIZE = 50;

const $ = (selector) => document.querySelector(selector);

const moneyFormat = new Intl.NumberFormat("ar-SA-u-nu-latn", { style: "currency", currency: CURRENCY });
const money = (value) => moneyFormat.format(value);

const state = {
  token: localStorage.getItem("token"),
  categories: [],
  transactions: [],
  total: 0,
  filters: {},
  editingTransaction: null,
  editingCategory: null,
  registering: false,
  chart: null,
  pending: 0,
  // أرقام تسلسلية لتجاهل الردود القديمة التي تصل متأخرة
  summaryRequest: 0,
  listRequest: 0,
};

/* ---------------- أدوات عامة ---------------- */
class ApiError extends Error {
  constructor(message, status) {
    super(message);
    this.status = status;
  }
}

function errorMessage(body, status) {
  if (typeof body?.detail === "string") return body.detail;
  if (Array.isArray(body?.detail)) {
    const fields = body.detail.map((item) => item.loc?.at(-1)).filter((f) => f && f !== "body");
    return fields.length ? `تحقق من الحقول: ${fields.join("، ")}` : "البيانات المدخلة غير صالحة";
  }
  return `حدث خطأ في الخادم (${status})`;
}

async function api(path, { method = "GET", body } = {}) {
  const headers = {};
  const token = state.token;
  if (token) headers.Authorization = `Bearer ${token}`;
  if (body) headers["Content-Type"] = "application/json";

  state.pending += 1;
  $("#loading").hidden = false;
  try {
    let response;
    try {
      response = await fetch(API_BASE + path, {
        method,
        headers,
        body: body ? JSON.stringify(body) : undefined,
        signal: AbortSignal.timeout(15000),
      });
    } catch {
      throw new ApiError("تعذر الاتصال بالخادم، تحقق من الشبكة وأعد المحاولة", 0);
    }
    const data = response.status === 204 ? null : await response.json().catch(() => null);
    // تغيّرت الجلسة أثناء الطلب: لا نعرض بيانات مستخدم سابق
    if (token !== state.token) throw new ApiError("", -1);
    if (!response.ok) {
      if (response.status === 401 && token) logout();
      throw new ApiError(errorMessage(data, response.status), response.status);
    }
    return data;
  } finally {
    state.pending -= 1;
    $("#loading").hidden = state.pending === 0;
  }
}

let toastTimer;
function toast(message, isError = false) {
  if (!message) return;
  const box = $("#toast");
  box.textContent = message;
  box.classList.toggle("toast-error", isError);
  box.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (box.hidden = true), 4500);
}

/** ينشئ عنصراً بأمان: النصوص تُضاف عبر textContent فقط (حماية من XSS). */
function el(tag, className = "", text = "") {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== "") node.textContent = text;
  return node;
}

function button(text, className, onClick) {
  const node = el("button", className, text);
  node.type = "button";
  node.addEventListener("click", onClick);
  return node;
}

function showError(selector, message) {
  const box = $(selector);
  box.textContent = message;
  box.hidden = !message;
}

/** يعطل زر الإرسال أثناء الطلب لمنع التكرار. */
async function withBusy(control, task) {
  control.disabled = true;
  try {
    await task();
  } finally {
    control.disabled = false;
  }
}

function localToday() {
  const now = new Date();
  return new Date(now - now.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
}

/* ---------------- المصادقة ---------------- */
function setAuthMode(registering) {
  state.registering = registering;
  const form = $("#auth-form");
  $("#name-field").hidden = !registering;
  form.elements.name.required = registering;
  form.elements.password.minLength = registering ? 8 : 1;
  form.elements.password.autocomplete = registering ? "new-password" : "current-password";
  form.querySelector("[type=submit]").textContent = registering ? "إنشاء الحساب" : "دخول";
  $("#auth-subtitle").textContent = registering ? "أنشئ حساباً جديداً (كلمة المرور 8 أحرف على الأقل)" : "سجّل الدخول للمتابعة";
  $("#auth-toggle").textContent = registering ? "لديك حساب؟ سجّل الدخول" : "ليس لديك حساب؟ أنشئ حساباً";
  showError("#auth-error", "");
}

function showAuth() {
  $("#app-view").hidden = true;
  $("#auth-view").hidden = false;
}

function logout() {
  localStorage.removeItem("token");
  state.token = null;
  state.categories = [];
  state.transactions = [];
  state.filters = {};
  $("#category-dialog").close();
  $("#transaction-form").reset();
  $("#filter-form").reset();
  $("#transactions").replaceChildren();
  $("#budgets").replaceChildren();
  $("#alerts").replaceChildren();
  $("#category-list").replaceChildren();
  $("#user-name").textContent = "";
  $("#filter-totals").textContent = "";
  for (const id of ["#total-income", "#total-expense", "#balance"]) $(id).textContent = "—";
  state.chart?.destroy();
  state.chart = null;
  showAuth();
}

async function startApp() {
  $("#auth-view").hidden = true;
  $("#app-view").hidden = false;
  $("#month").value ||= localToday().slice(0, 7);
  resetTransactionForm();
  await loadAll();
}

async function loadAll() {
  showError("#load-error-text", "");
  $("#load-error").hidden = true;
  try {
    const user = await api("/auth/me");
    $("#user-name").textContent = `مرحباً، ${user.name}`;
    await loadCategories();
    await refreshData();
  } catch (error) {
    if (error.status === 401 || error.status === -1) return;
    showError("#load-error-text", error.message);
    $("#load-error").hidden = false;
  }
}

const refreshData = () => Promise.all([loadSummary(), loadTransactions()]);

/* ---------------- الملخص والرسم ---------------- */
async function loadSummary() {
  const request = ++state.summaryRequest;
  const month = $("#month").value || localToday().slice(0, 7);
  const summary = await api(`/analytics/summary?month=${month}`);
  if (request !== state.summaryRequest) return;

  $("#total-income").textContent = money(summary.total_income);
  $("#total-expense").textContent = money(summary.total_expense);
  $("#balance").textContent = money(summary.balance);
  $("#balance").className = `stat ${summary.balance < 0 ? "text-rose-700" : "text-slate-800"}`;
  renderBudgets(summary.categories);
  renderAlerts(summary.categories);
  renderChart(summary.categories);
}

function renderBudgets(categories) {
  const list = $("#budgets");
  list.replaceChildren();
  if (!categories.length) list.append(el("li", "text-sm text-slate-500", "لا توجد تصنيفات مصاريف بعد"));

  for (const item of categories) {
    const row = el("li");
    const head = el("div", "mb-1 flex flex-wrap justify-between gap-x-3 text-sm");
    const detail = item.monthly_limit === null
      ? `${money(item.spent)} (بدون سقف)`
      : `${money(item.spent)} من ${money(item.monthly_limit)} · ${item.percentage}%`;
    head.append(el("span", "font-semibold", item.name), el("span", "text-slate-500", detail));
    row.append(head);

    if (item.monthly_limit !== null) {
      const bar = el("div", "progress");
      bar.setAttribute("role", "progressbar");
      bar.setAttribute("aria-label", item.name);
      bar.setAttribute("aria-valuemin", "0");
      bar.setAttribute("aria-valuemax", "100");
      bar.setAttribute("aria-valuenow", String(Math.min(item.percentage, 100)));
      const fill = el("div", `progress-${item.status}`);
      fill.style.width = `${Math.min(item.percentage, 100)}%`;
      bar.append(fill);
      row.append(bar);
    }
    list.append(row);
  }
}

function renderAlerts(categories) {
  const box = $("#alerts");
  box.replaceChildren();
  for (const item of categories) {
    if (item.status === "exceeded") {
      box.append(el("div", "error-box", `تجاوزت ميزانية «${item.name}» (${item.percentage}%)`));
    } else if (item.status === "warning") {
      box.append(el("div", "error-box alert-warning", `اقتربت من سقف «${item.name}» (${item.percentage}%)`));
    }
  }
}

function renderChart(categories) {
  const spent = categories.filter((item) => item.spent > 0).sort((a, b) => b.spent - a.spent);
  $("#chart-box").hidden = !spent.length;
  $("#chart-empty").hidden = spent.length > 0;
  state.chart?.destroy();
  state.chart = null;
  if (!spent.length) return;

  if (typeof Chart === "undefined") {
    $("#chart-box").hidden = true;
    $("#chart-empty").hidden = false;
    $("#chart-empty").textContent = "تعذر تحميل مكتبة الرسم البياني";
    return;
  }
  $("#chart-empty").textContent = "لا توجد مصاريف في هذا الشهر";
  const colors = ["#4f46e5", "#0891b2", "#d97706", "#db2777", "#059669", "#7c3aed", "#dc2626", "#64748b"];
  state.chart = new Chart($("#chart"), {
    type: "doughnut",
    data: {
      labels: spent.map((item) => item.name),
      datasets: [{ data: spent.map((item) => item.spent), backgroundColor: spent.map((_, i) => colors[i % colors.length]) }],
    },
    options: {
      maintainAspectRatio: false,
      plugins: {
        legend: { position: "bottom", rtl: true, textDirection: "rtl" },
        tooltip: { rtl: true, textDirection: "rtl", callbacks: { label: (ctx) => ` ${money(ctx.parsed)}` } },
      },
    },
  });
}

/* ---------------- التصنيفات ---------------- */
async function loadCategories() {
  state.categories = await api("/categories");
  fillTransactionCategories();
  fillFilterCategories();
  renderCategoryList();
}

const option = (value, text) => new Option(text, value);
const typeName = (type) => (type === "income" ? "دخل" : "مصروف");

function fillTransactionCategories() {
  const form = $("#transaction-form");
  const select = form.elements.category_id;
  const previous = select.value;
  const matching = state.categories.filter((c) => c.type === form.elements.type.value);
  select.replaceChildren(...matching.map((c) => option(c.id, c.name)));
  if (!matching.length) select.append(option("", "أضف تصنيفاً أولاً"));
  if (matching.some((c) => String(c.id) === previous)) select.value = previous;
}

function fillFilterCategories() {
  const select = $("#filter-form").elements.category_id;
  const previous = select.value;
  select.replaceChildren(option("", "الكل"), ...state.categories.map((c) => option(c.id, `${c.name} (${typeName(c.type)})`)));
  if (state.categories.some((c) => String(c.id) === previous)) select.value = previous;
  else delete state.filters.category_id;
}

function renderCategoryList() {
  const list = $("#category-list");
  list.replaceChildren();
  for (const category of state.categories) {
    const row = el("li", "flex flex-wrap items-center justify-between gap-2 py-2 text-sm");
    const limit = category.monthly_limit === null ? "" : ` · السقف ${money(category.monthly_limit)}`;
    const info = el("span", "", `${category.name} — ${typeName(category.type)}${limit}`);
    const actions = el("span", "flex gap-3");
    actions.append(
      button("تعديل", "link", () => editCategory(category)),
      button("حذف", "link link-danger", () => deleteCategory(category)),
    );
    row.append(info, actions);
    list.append(row);
  }
}

function resetCategoryForm() {
  state.editingCategory = null;
  const form = $("#category-form");
  form.reset();
  form.elements.monthly_limit.disabled = false;
  $("#save-category").textContent = "إضافة تصنيف";
  $("#cancel-category").hidden = true;
  showError("#category-error", "");
}

function editCategory(category) {
  resetCategoryForm();
  state.editingCategory = category.id;
  const form = $("#category-form");
  form.elements.name.value = category.name;
  form.elements.type.value = category.type;
  form.elements.monthly_limit.value = category.monthly_limit ?? "";
  form.elements.monthly_limit.disabled = category.type === "income";
  $("#save-category").textContent = "حفظ التعديل";
  $("#cancel-category").hidden = false;
  form.elements.name.focus();
}

async function deleteCategory(category) {
  if (!confirm(`حذف التصنيف «${category.name}»؟`)) return;
  try {
    await api(`/categories/${category.id}`, { method: "DELETE" });
    resetCategoryForm();
    await loadCategories();
    await refreshData();
    toast("تم حذف التصنيف");
  } catch (error) {
    showError("#category-error", error.message);
  }
}

async function saveCategory(event) {
  event.preventDefault();
  const form = event.target;
  const { name, type, monthly_limit } = form.elements;
  const body = {
    name: name.value,
    type: type.value,
    monthly_limit: type.value === "expense" && monthly_limit.value ? monthly_limit.value : null,
  };
  const id = state.editingCategory;
  await withBusy($("#save-category"), async () => {
    try {
      await api(id ? `/categories/${id}` : "/categories", { method: id ? "PUT" : "POST", body });
      resetCategoryForm();
      await loadCategories();
      await refreshData();
      toast("تم حفظ التصنيف");
    } catch (error) {
      showError("#category-error", error.message);
    }
  });
}

/* ---------------- العمليات ---------------- */
async function loadTransactions(append = false) {
  const request = ++state.listRequest;
  const params = new URLSearchParams({
    ...state.filters,
    limit: PAGE_SIZE,
    offset: append ? state.transactions.length : 0,
  });
  const page = await api(`/transactions?${params}`);
  if (request !== state.listRequest) return;

  state.transactions = append ? state.transactions.concat(page.items) : page.items;
  state.total = page.total;
  $("#filter-totals").textContent =
    `${page.total} عملية · الدخل ${money(page.income_total)} · المصاريف ${money(page.expense_total)}`;
  renderTransactions();
}

function renderTransactions() {
  const body = $("#transactions");
  body.replaceChildren();
  $("#load-more").hidden = state.transactions.length >= state.total;

  if (!state.transactions.length) {
    const cell = el("td", "cell py-8 text-center text-slate-500", "لا توجد عمليات مطابقة");
    cell.colSpan = 5;
    const row = el("tr");
    row.append(cell);
    body.append(row);
    return;
  }
  for (const tx of state.transactions) {
    const row = el("tr", "border-b border-slate-100");
    const income = tx.category.type === "income";
    const amount = el("td", `cell font-semibold ${income ? "text-emerald-700" : "text-rose-700"}`);
    amount.append(el("bdi", "", `${income ? "+" : "−"} ${money(tx.amount)}`));
    const actions = el("td", "cell whitespace-nowrap");
    const group = el("div", "flex gap-3");
    group.append(
      button("تعديل", "link", () => editTransaction(tx)),
      button("حذف", "link link-danger", () => deleteTransaction(tx)),
    );
    actions.append(group);
    row.append(
      el("td", "cell whitespace-nowrap", tx.occurred_at),
      el("td", "cell", tx.category.name),
      el("td", "cell text-slate-500", tx.note ?? "—"),
      amount,
      actions,
    );
    body.append(row);
  }
}

function resetTransactionForm() {
  state.editingTransaction = null;
  const form = $("#transaction-form");
  form.reset();
  form.elements.occurred_at.value = localToday();
  fillTransactionCategories();
  $("#form-title").textContent = "إضافة عملية";
  $("#save-transaction").textContent = "إضافة";
  $("#cancel-edit").hidden = true;
}

function editTransaction(tx) {
  state.editingTransaction = tx.id;
  const form = $("#transaction-form");
  form.elements.type.value = tx.category.type;
  fillTransactionCategories();
  form.elements.category_id.value = tx.category_id;
  form.elements.amount.value = tx.amount;
  form.elements.occurred_at.value = tx.occurred_at;
  form.elements.note.value = tx.note ?? "";
  $("#form-title").textContent = "تعديل عملية";
  $("#save-transaction").textContent = "حفظ التعديل";
  $("#cancel-edit").hidden = false;
  form.scrollIntoView({ behavior: "smooth", block: "center" });
  form.elements.amount.focus({ preventScroll: true });
}

async function deleteTransaction(tx) {
  if (!confirm(`حذف عملية «${tx.category.name}» بمبلغ ${money(tx.amount)}؟`)) return;
  try {
    await api(`/transactions/${tx.id}`, { method: "DELETE" });
    if (state.editingTransaction === tx.id) resetTransactionForm();
    toast("تم حذف العملية");
    await refreshData();
  } catch (error) {
    toast(error.message, true);
  }
}

async function saveTransaction(event) {
  event.preventDefault();
  const { category_id, amount, occurred_at, note } = event.target.elements;
  if (!category_id.value) return toast("أضف تصنيفاً من هذا النوع أولاً", true);
  const body = {
    category_id: Number(category_id.value),
    amount: amount.value,
    occurred_at: occurred_at.value,
    note: note.value || null,
  };
  const id = state.editingTransaction;
  await withBusy($("#save-transaction"), async () => {
    try {
      await api(id ? `/transactions/${id}` : "/transactions", { method: id ? "PUT" : "POST", body });
      resetTransactionForm();
      // ننتقل إلى شهر العملية حتى يظهر أثرها في البطاقات
      $("#month").value = body.occurred_at.slice(0, 7);
      toast("تم حفظ العملية");
      await refreshData();
    } catch (error) {
      toast(error.message, true);
    }
  });
}

/* ---------------- ربط الأحداث ---------------- */
$("#auth-toggle").addEventListener("click", () => setAuthMode(!state.registering));

$("#auth-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.target;
  const body = { email: form.elements.email.value, password: form.elements.password.value };
  if (state.registering) body.name = form.elements.name.value;
  showError("#auth-error", "");
  await withBusy(form.querySelector("[type=submit]"), async () => {
    try {
      const result = await api(state.registering ? "/auth/register" : "/auth/login", { method: "POST", body });
      state.token = result.access_token;
      localStorage.setItem("token", state.token);
      form.reset();
      setAuthMode(false);
      await startApp();
    } catch (error) {
      showError("#auth-error", error.message);
    }
  });
});

$("#logout").addEventListener("click", logout);
$("#retry").addEventListener("click", loadAll);
$("#month").addEventListener("change", () => loadSummary().catch((e) => toast(e.message, true)));

$("#transaction-form").addEventListener("submit", saveTransaction);
$("#transaction-form").elements.type.addEventListener("change", fillTransactionCategories);
$("#cancel-edit").addEventListener("click", resetTransactionForm);

$("#filter-form").addEventListener("submit", (event) => {
  event.preventDefault();
  state.filters = Object.fromEntries([...new FormData(event.target)].filter(([, value]) => value));
  loadTransactions().catch((e) => toast(e.message, true));
});
$("#filter-form").addEventListener("reset", () => {
  if (!state.token) return;
  state.filters = {};
  loadTransactions().catch((e) => toast(e.message, true));
});
$("#load-more").addEventListener("click", (event) =>
  withBusy(event.target, () => loadTransactions(true).catch((e) => toast(e.message, true))),
);

$("#manage-categories").addEventListener("click", () => {
  resetCategoryForm();
  $("#category-dialog").showModal();
});
$("#close-categories").addEventListener("click", () => $("#category-dialog").close());
$("#category-form").addEventListener("submit", saveCategory);
$("#category-form").elements.type.addEventListener("change", (event) => {
  const limit = $("#category-form").elements.monthly_limit;
  limit.disabled = event.target.value === "income";
  if (limit.disabled) limit.value = "";
});
$("#cancel-category").addEventListener("click", resetCategoryForm);

if (state.token) startApp();
else showAuth();
