// 우측 하단 AI 도우미 위젯. 실제 프랜솔에는 이 파일 + 패널 HTML만 넣으면 된다.
(() => {
  const panel = document.getElementById("panel"), msgs = document.getElementById("msgs");
  const input = document.getElementById("q");
  const history = [];
  const esc = s => String(s).replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
  const EXAMPLES = ["아이스 아메리카노 레시피 알려줘", "어제 리뷰가 안 좋았던 매장은?", "QSC 점수 낮은 매장", "교육 이수율 어디서 봐?", "직원 월급 어디서 줘?"];

  document.getElementById("fab").onclick = () => { panel.hidden = !panel.hidden; if (!panel.hidden) input.focus(); };
  document.getElementById("close").onclick = () => (panel.hidden = true);
  document.getElementById("chips").innerHTML = EXAMPLES.map(e => `<button type="button">${e}</button>`).join("");
  document.getElementById("chips").onclick = e => { if (e.target.tagName === "BUTTON") send(e.target.textContent); };
  document.getElementById("ask").onsubmit = e => { e.preventDefault(); if (input.value.trim()) send(input.value.trim()); };

  fetch("/api/info").then(r => r.json()).then(i => {
    document.getElementById("mode").textContent = i.mode === "llm" ? `기본 모드 + AI(${i.llm} · ${i.model})` : `기본 모드(${i.search === "embedding" ? "임베딩 검색" : "키워드"}) · AI 미연결`;
  });
  add("a", "안녕하세요! 프랜솔 AI 도우미예요.\n레시피·매뉴얼 검색, 리뷰·QSC 요약, 메뉴 위치 안내를 도와드려요.");

  // 답변의 [이름](/brand/...) 링크 → '이동' 버튼, **굵게** → <b>
  // 이름 안에 대괄호가 한 번 들어가도 된다: [[3단계] 매장점검표 관리(으)로 이동](/brand/...)
  function render(text) {
    const links = [];
    let body = esc(text).replace(/\[((?:[^\[\]]|\[[^\]]*\])+)\]\((\/[^)\s]+)\)/g, (_, label, path) => { links.push([label, path]); return ""; });
    body = body.replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/\n{3,}/g, "\n\n").trim();
    const go = links.length ? `<div class="go">${links.map(([l, p]) => `<a href="#${p}">${l}</a>`).join("")}</div>` : "";
    return body + go;
  }
  function add(role, text) {
    const div = document.createElement("div");
    div.className = "m " + role;
    div.innerHTML = role === "a" ? render(text) : esc(text);
    msgs.appendChild(div); msgs.scrollTop = msgs.scrollHeight;
    return div;
  }
  async function send(text) {
    input.value = ""; add("u", text);
    const wait = add("a", "…"); wait.classList.add("typing");
    try {
      const r = await fetch("/api/chat", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message: text, history, brand_id: 298, role: "staff" }) });
      const out = await r.json();
      wait.remove(); add("a", out.answer);
      history.push({ role: "user", content: text }, { role: "assistant", content: out.answer });
    } catch (e) { wait.remove(); add("a", "서버에 연결하지 못했어요."); }
  }
})();
