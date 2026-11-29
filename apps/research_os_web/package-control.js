(() => {
  const $ = (id) => document.getElementById(id);
  const state = { packages: [], selected: null };
  const labels = {
    EXECUTABLE_VERIFIED: "ตรวจสอบ Executor แล้ว",
    PARTIAL: "ทำงานได้บางส่วน",
    OBSERVE_ONLY: "อ่านอย่างเดียว",
    MISSING_EXECUTOR: "ยังไม่มี Executor",
    BLOCKED_EXTERNAL: "รอเงื่อนไขภายนอก",
    UNKNOWN: "ยังไม่มีหลักฐาน"
  };
  const safe = (value) => String(value ?? "");
  function node(tag, className, value) {
    const el = document.createElement(tag);
    if (className) el.className = className;
    if (value !== undefined) el.textContent = safe(value);
    return el;
  }
  function matches(item, query, status) {
    if (status && item.function_status !== status) return false;
    const haystack = [item.id,item.name,item.surface,item.authority,...(item.functions||[]),...(item.gaps||[])].join(" ").toLowerCase();
    return haystack.includes(query);
  }
  function renderList() {
    const query = $("search").value.trim().toLowerCase();
    const status = $("statusFilter").value;
    const filtered = state.packages.filter(item => matches(item, query, status));
    $("packageList").replaceChildren();
    $("summary").textContent = filtered.length + " / " + state.packages.length + " packages · read only";
    if (!filtered.length) {
      $("packageList").append(node("div","empty","ไม่พบ Package ที่ตรงกับเงื่อนไข"));
      return;
    }
    for (const item of filtered) {
      const button = node("button","package-card");
      button.type = "button";
      button.setAttribute("aria-pressed", String(state.selected === item.id));
      button.addEventListener("click", () => {
        state.selected = item.id;
        renderList();
        renderInspector(item);
      });
      const heading = node("div","card-heading");
      heading.append(node("strong","",item.name), node("span","status "+item.function_status.toLowerCase().replaceAll("_","-"),labels[item.function_status] || item.function_status));
      button.append(heading);
      button.append(node("code","package-id",item.id));
      button.append(node("p","card-meta",item.surface+" · "+item.page_status+" · "+item.functions.length+" functions"));
      button.append(node("p","card-gap",item.gaps.length ? item.gaps.length+" open gaps" : "No listed gaps"));
      $("packageList").append(button);
    }
  }
  function renderInspector(item) {
    const panel = $("inspector");
    panel.replaceChildren();
    panel.append(node("p","eyebrow","FUNCTION INSPECTOR"));
    panel.append(node("h2","",item.name));
    panel.append(node("code","package-id",item.id));
    panel.append(node("p","", "สถานะ: "+(labels[item.function_status] || item.function_status)));
    panel.append(node("p","muted","Authority: "+(item.authority || "ไม่ระบุ")));
    panel.append(node("div","readonly","READ ONLY — ไม่มีคำสั่ง Execute หรือ mutation ในหน้านี้"));
    panel.append(node("h3","","Functions"));
    const functions = item.functions || [];
    if (!functions.length) panel.append(node("p","muted","ยังไม่มี Function ที่ยืนยันได้"));
    for (const fn of functions) {
      const row = node("div","function-row");
      row.append(node("code","",fn),node("span","small-status",item.function_status));
      panel.append(row);
    }
    panel.append(node("h3","","Open gaps"));
    if (!(item.gaps||[]).length) panel.append(node("p","muted","ไม่มีช่องว่างที่บันทึกไว้"));
    for (const gap of item.gaps || []) panel.append(node("li","gap-item",gap));
    panel.append(node("h3","","Test evidence"));
    if (!(item.tests||[]).length) panel.append(node("p","muted","ยังไม่มี test reference ที่ระบุ"));
    for (const test of item.tests || []) panel.append(node("code","test-ref",test));
    panel.append(node("p","muted","การแสดง Function ในรายการนี้ไม่ได้หมายความว่ามี API Executor พร้อมใช้งาน ต้องผ่าน authorization, schema validation, audit และ exact-SHA tests ก่อน"));
  }
  async function load() {
    try {
      const response = await fetch("/v1/control-center/packages", {headers:{"Accept":"application/json"},credentials:"same-origin"});
      const payload = await response.json();
      if (!response.ok) throw new Error(payload.error || "HTTP "+response.status);
      if (payload.execution_enabled !== false || payload.authority !== "read_only_inventory" || !Array.isArray(payload.packages)) {
        throw new Error("API returned an unsupported inventory contract");
      }
      state.packages = payload.packages;
      renderList();
      if (state.packages.length) {
        const first = state.packages[0];
        state.selected = first.id;
        renderList();
        renderInspector(first);
      }
    } catch (error) {
      $("packageList").replaceChildren(node("div","empty error","โหลด Package Inventory ไม่สำเร็จ: "+error.message));
      $("summary").textContent = "API unavailable";
    }
  }
  $("search").addEventListener("input",renderList);
  $("statusFilter").addEventListener("change",renderList);
  load();
})();
