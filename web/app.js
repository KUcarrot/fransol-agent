// 프랜솔 모양 모의 화면 (해시 라우팅). 실제 프랜솔 주소 구조(/brand/{id}/recipe 등)를 그대로 따른다.
const BRAND = 298;
const ROLE = "staff";   // 본사직원 계정 기준 (master로 바꾸면 마스터 메뉴 전체)
const yn = v => v ? "Y" : "N";
const D = {};
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const $ = s => document.querySelector(s);

async function load() {
  for (const k of ["menu", "recipes", "manuals", "reviews", "qsc", "shops"]) D[k] = await (await fetch(`/api/data/${k}`)).json();
  D.menu = D.menu.filter(m => (m.roles || ["master"]).includes(ROLE));   // 권한 있는 메뉴만
  renderSide();
  window.addEventListener("hashchange", route);
  if (!location.hash) location.hash = `#/brand/${BRAND}/mainDashboard/dashboard`;
  else route();
}

function parse() {
  const h = location.hash.slice(1) || "/";
  const [path, qs] = h.split("?");
  return { path: decodeURIComponent(path).replace(/\/$/, ""), q: Object.fromEntries(new URLSearchParams(qs || "")) };
}
const menuOf = path => D.menu.find(m => m.path.replace("{brandId}", BRAND).replace(/\/$/, "") === path);

function renderSide() {
  let html = `<div class="brand"><b>브랜드0082</b><small>기타 외식 · 데모 카페</small></div>`, g1 = "", g2 = "";
  for (const m of D.menu) {
    const [a, b] = m.group.split(" > ");
    if (a !== g1) { html += `<h4>${esc(a)}</h4>`; g1 = a; g2 = ""; }
    if (b && b !== g2) { html += `<h5>${esc(b)}</h5>`; g2 = b; }
    html += `<a href="#${m.path.replace("{brandId}", BRAND)}" data-id="${m.id}">${esc(m.name)}</a>`;
  }
  $("#side").innerHTML = html;
}

function route() {
  const { path, q } = parse();
  const m = menuOf(path);
  document.querySelectorAll(".side a").forEach(a => a.classList.toggle("on", m && a.dataset.id === m.id));
  $("#crumb").innerHTML = m ? `${esc(m.group)} &gt; <b>${esc(m.name)}</b>` : "";
  const page = $("#page");
  page.innerHTML = m ? (PAGES[m.id] || placeholder)(m, q) : `<div class="empty">없는 화면이에요.</div>`;
  page.classList.remove("flash"); void page.offsetWidth; page.classList.add("flash");
  const sel = page.querySelector(".sel, .detail");
  if (sel) sel.scrollIntoView({ block: "center", behavior: "smooth" });
  if (m && m.search_params) for (const k of Object.keys(m.search_params)) if (q[k] === "true") openCreate(m);
}

const head = (m, extra = "") => `<h2>${esc(m.name)}</h2><p class="desc">${esc(m.desc)}</p>${extra}`;
const placeholder = m => head(m) + `<div class="empty">프로토타입에서는 이 화면의 내용은 생략했어요.<br>AI 도우미가 이 화면으로 정확히 이동하는지만 확인합니다.</div>`;
const deepHint = q => Object.keys(q).length
  ? `<div class="hint">AI 도우미 딥링크로 열린 화면이에요. 전달된 조건: ${Object.entries(q).map(([k, v]) => `<b>${esc(k)}</b>=${esc(v)}`).join(", ")}</div>` : "";

function openCreate(m) {
  const box = document.createElement("div");
  box.className = "modal-back";
  box.innerHTML = `<div class="modal"><h3>${esc(m.name.replace(/^\[\d단계\] /, ""))} 새로 만들기</h3>
    <label>이름</label><input placeholder="예: 2026년 12월 정기 점검"><div class="row">
    <button class="btn" onclick="this.closest('.modal-back').remove()">취소</button>
    <button class="btn primary" onclick="this.closest('.modal-back').remove()">다음</button></div></div>`;
  document.body.appendChild(box);
}

const PAGES = {
  recipe(m, q) {
    const kw = (q.keyword || "").replace(/\s/g, "");
    const rows = D.recipes.filter(r => !kw || (r.title + r.aliases.join("")).replace(/\s/g, "").includes(kw));
    const cats1 = [...new Set(D.recipes.map(r => r.category1))];
    let html = head(m, deepHint(q)) + `<div class="filters">
      <select><option>대분류(전체)</option>${cats1.map(c => `<option>${c}</option>`).join("")}</select>
      <select><option>중분류(전체)</option></select>
      <input id="kw" placeholder="검색어 입력" value="${esc(q.keyword || "")}">
      <button onclick="location.hash='#/brand/${BRAND}/recipe?keyword='+encodeURIComponent(document.getElementById('kw').value)">검색</button>
      <button onclick="location.hash='#/brand/${BRAND}/recipe'">초기화</button></div>
      <table><tr><th>번호</th><th>대분류</th><th>중분류</th><th>제목</th><th>라벨</th><th>이미지</th><th>PDF</th><th>동영상</th><th>외부링크</th><th>공개 여부</th><th>등록일자</th></tr>`;
    for (const r of rows) html += `<tr class="click ${String(r.id) === q.id ? "sel" : ""}" onclick="location.hash='#/brand/${BRAND}/recipe?id=${r.id}'">
      <td>${r.id}</td><td>${r.category1}</td><td>${r.category2}</td><td><b>${esc(r.title)}</b></td>
      <td>${r.label ? `<span class="badge amber">${r.label}</span>` : ""}</td><td>${yn(r.has_image)}</td><td>${yn(r.has_pdf)}</td><td>${yn(r.has_video)}</td><td>${yn(r.has_link)}</td>
      <td>${r.is_public ? "공개" : '<span class="badge red">비공개</span>'}</td><td>${r.created_at}</td></tr>`;
    html += `</table>` + (rows.length ? "" : `<div class="empty">검색 결과가 없어요.</div>`);
    const r = D.recipes.find(x => String(x.id) === q.id);
    if (r) html += `<div class="detail"><h3>${esc(r.title)}</h3><p><b>재료</b> ${r.ingredients.map(esc).join(", ")}</p><ol>${r.steps.map(s => `<li>${esc(s)}</li>`).join("")}</ol></div>`;
    return html;
  },
  manual(m, q) {
    let html = head(m, deepHint(q)) + `<table><tr><th>번호</th><th>대분류</th><th>중분류</th><th>제목</th><th>라벨</th><th>이미지</th><th>PDF</th><th>동영상</th><th>외부링크</th><th>공개 여부</th><th>등록일자</th></tr>`;
    for (const r of D.manuals) html += `<tr class="click ${String(r.id) === q.id ? "sel" : ""}" onclick="location.hash='#/brand/${BRAND}/manual?id=${r.id}'">
      <td>${r.id}</td><td>${r.category1}</td><td>${r.category2}</td><td><b>${esc(r.title)}</b></td>
      <td>${r.label ? `<span class="badge amber">${r.label}</span>` : ""}</td><td>${yn(r.has_image)}</td><td>${yn(r.has_pdf)}</td><td>${yn(r.has_video)}</td><td>${yn(r.has_link)}</td>
      <td>${r.is_public ? "공개" : '<span class="badge red">비공개</span>'}</td><td>${r.created_at}</td></tr>`;
    html += `</table>`;
    const r = D.manuals.find(x => String(x.id) === q.id);
    if (r) html += `<div class="detail"><h3>${esc(r.title)}</h3><ul>${r.body.map(s => `<li>${esc(s)}</li>`).join("")}</ul></div>`;
    return html;
  },
  review_by_shop(m, q) {
    const dates = D.reviews.map(r => r.date).sort();
    const start = q.start || dates[dates.length - 1], end = q.end || start;
    const shops = q.shops == null ? null : new Set(q.shops.split(","));
    const scope = new URLSearchParams();
    for (const key of ["region", "shops", "sentiment", "exclude_sentiment", "platform", "rating", "rating_min", "rating_max", "has_reply", "category"])
      if (q[key] != null) scope.set(key, q[key]);
    const scopeSuffix = scope.toString() ? `&${scope}` : "";
    const rows = D.reviews.filter(r => r.date >= start && r.date <= end
      && (q.region == null || r.region === q.region)
      && (shops == null || shops.has(r.shop))
      && (q.sentiment == null || r.sentiment === q.sentiment)
      && (q.exclude_sentiment == null || r.sentiment !== q.exclude_sentiment)
      && (q.platform == null || r.platform === q.platform)
      && (q.rating == null || r.rating === Number(q.rating))
      && (q.rating_min == null || (r.rating != null && r.rating >= Number(q.rating_min)))
      && (q.rating_max == null || (r.rating != null && r.rating <= Number(q.rating_max)))
      && (q.has_reply == null || String(r.has_reply) === q.has_reply)
      && (q.category == null || r.categories.includes(q.category)));
    const by = Object.create(null);
    for (const r of rows) (by[r.shop] ||= []).push(r);
    const rank = Object.entries(by).map(([s, rs]) => {
      const ratings = rs.filter(r => r.rating != null).map(r => r.rating);
      return {
        s, n: rs.length, rated: ratings.length,
        avg: ratings.length ? ratings.reduce((sum, rating) => sum + rating, 0) / ratings.length : null,
        neg: rs.filter(r => r.sentiment === "부정").length,
        ai: rs.reduce((sum, r) => sum + r.ai_score, 0) / rs.length,
      };
    }).sort((a, b) => Number(a.avg === null) - Number(b.avg === null)
      || (a.avg ?? a.ai) - (b.avg ?? b.ai) || b.neg - a.neg);
    let html = head(m, deepHint(q)) + `<div class="filters"><input type="date" value="${esc(start)}" id="d1"><input type="date" value="${esc(end)}" id="d2">
      <button onclick="location.hash='#/brand/${BRAND}/review-analysis?start='+d1.value+'&end='+d2.value+'${esc(scopeSuffix)}'">조회</button></div>
      <table><tr><th>순위</th><th>매장</th><th>리뷰</th><th>평균 별점</th><th>AI 스코어 (5점)</th><th>부정 리뷰</th></tr>`;
    rank.forEach((r, i) => {
      const params = new URLSearchParams(scope);
      params.set("start", start);
      params.set("end", end);
      params.set("shop", r.s);
      html += `<tr class="click ${r.s === q.shop ? "sel" : ""}" onclick="location.hash='#/brand/${BRAND}/review-analysis?${esc(params.toString())}'">
      <td>${i + 1}</td><td><b>${esc(r.s)}</b></td><td>${r.n}</td><td>${r.avg === null ? "—" : `★ ${r.avg.toFixed(2)} (${r.rated}건)`}</td><td>${r.ai.toFixed(2)}</td>
      <td>${r.neg ? `<span class="badge ${r.neg / r.n > .5 ? "red" : "amber"}">${r.neg}건</span>` : "-"}</td></tr>`;
    });
    html += `</table>`;
    if (!rank.length) html += `<div class="empty">조회 조건에 맞는 리뷰가 없어요.</div>`;
    if (q.shop && by[q.shop]) html += `<div class="detail"><h3>${esc(q.shop)} 리뷰 (${esc(start)}${end !== start ? " ~ " + esc(end) : ""})</h3><table>
      <tr><th>방문일</th><th>플랫폼</th><th>감정</th><th>AI 스코어 (5점)</th><th>별점</th><th>리뷰 카테고리</th><th>리뷰 키워드</th><th>리뷰 원문</th><th>답글</th><th>주문 방식</th><th>대기</th></tr>
      ${by[q.shop].sort((a, b) => a.ai_score - b.ai_score).map(r => `<tr><td>${r.visited_at}</td><td>${r.platform}</td>
      <td>${r.sentiment === "부정" ? '<span class="badge red">부정</span>' : r.sentiment}</td><td>${r.ai_score}</td><td>${r.rating == null ? "—" : `★ ${r.rating}`}</td>
      <td>${esc(r.category || "—")}</td><td>${esc(r.review_keywords.join(", ") || "—")}</td><td>${esc(r.text)}</td><td>${r.has_reply == null ? "—" : yn(r.has_reply)}</td><td>${esc(r.order_type ?? "—")}</td><td>${esc(r.wait ?? "—")}</td></tr>`).join("")}</table></div>`;
    return html;
  },
  qsc_dashboard(m, q) {
    const latest = {};
    for (const x of [...D.qsc].sort((a, b) => a.date.localeCompare(b.date))) latest[x.shop] = x;
    const rows = Object.values(latest).sort((a, b) => a.total - b.total);
    return head(m, deepHint(q)) + `<table><tr><th>매장</th><th>점검일</th><th>총점</th><th>품질(Q)</th><th>서비스(S)</th><th>청결(C)</th><th>개선조치</th></tr>
      ${rows.map(r => `<tr class="click" onclick="location.hash='#/brand/${BRAND}/qsc/report/detail?shop=${encodeURIComponent(r.shop)}'"><td><b>${r.shop}</b></td><td>${r.date}</td>
      <td><span class="badge ${r.total < 80 ? "red" : r.total < 90 ? "amber" : "green"}">${r.total}점</span></td>
      <td>${r.by_category.Q}</td><td>${r.by_category.S}</td><td>${r.by_category.C}</td><td>${r.improved ? "완료" : '<span class="badge red">미완료</span>'}</td></tr>`).join("")}</table>`;
  },
  qsc_detail(m, q) {
    const shops = [...new Set(D.qsc.map(x => x.shop))];
    const shop = q.shop || shops[0];
    const list = D.qsc.filter(x => x.shop === shop).sort((a, b) => b.date.localeCompare(a.date));
    const r = list[0];
    if (!r) return head(m, deepHint(q)) + `<div class="empty">해당 매장의 QSC 점검 기록이 없어요.</div>`;
    return head(m, deepHint(q)) + `<div class="filters"><select onchange="location.hash='#/brand/${BRAND}/qsc/report/detail?shop='+encodeURIComponent(this.value)">
      ${shops.map(s => `<option ${s === shop ? "selected" : ""}>${s}</option>`).join("")}</select></div>
      <div class="detail"><h3>${shop} · ${r.date} · ${r.inspector} · 총점 ${r.total}점</h3><table><tr><th>영역</th><th>항목</th><th>점수</th><th>비고</th></tr>
      ${r.items.map(i => `<tr class="${i.score <= 3 ? "sel" : ""}"><td>${i.category}</td><td>${i.item}</td><td>${i.score}/${i.max}</td><td>${esc(i.note)}</td></tr>`).join("")}</table></div>`;
  },
  dashboard(m) {
    const yest = D.reviews.map(r => r.date).sort().pop();
    const neg = D.reviews.filter(r => r.date === yest && r.sentiment === "부정").length;
    return head(m) + `<div class="hint">오른쪽 아래 파란 버튼을 눌러 AI 도우미에게 물어보세요.</div>
      <table><tr><th>지표</th><th>값</th></tr><tr><td>매장 수</td><td>${D.shops.length}</td></tr><tr><td>어제 부정 리뷰</td><td>${neg}건</td></tr>
      <tr><td>등록 레시피</td><td>${D.recipes.length}개</td></tr><tr><td>등록 매뉴얼</td><td>${D.manuals.length}개</td></tr></table>`;
  },
};

load();
