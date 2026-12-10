// 우측 하단 AI 도우미 위젯. 실제 프랜솔에는 이 파일 + 패널 HTML만 넣으면 된다.
(() => {
  const panel = document.getElementById("panel"), msgs = document.getElementById("msgs");
  const input = document.getElementById("q");
  const mode = document.getElementById("mode");
  const routingLabels = { jeff: "Jeff + LLM", jev: "JEV + LLM", legacy: "키워드 + 임베딩" };
  const history = [];
  const esc = s => String(s).replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
  const UNSURE = ["어떤 작업을 원하시는지", "질문을 이해하지 못했어요", "어떤 프랜솔 화면을 찾으시나요"];
  let unsure = 0;
  let hasReply = false;
  const EXAMPLES = ["아이스 아메리카노 레시피 알려줘", "어제 리뷰가 안 좋았던 매장은?", "QSC 점수 낮은 매장", "교육 이수율 어디서 봐?", "직원 월급 어디서 줘?"];

  // AI 창과 채널톡 창은 같은 자리에 열리므로 한 번에 하나만 연다.
  // 실제 프랜솔에서는 채널톡 SDK의 ChannelIO('showMessenger') / ChannelIO('hideMessenger')와
  // onShowMessenger 이벤트로 아래 showAI / showHuman을 연결하면 된다.
  const fab = document.getElementById("fab"), ctFab = document.getElementById("ctFab"), ctPanel = document.getElementById("ctPanel");
  function showAI(open) {
    panel.hidden = !open; fab.classList.toggle("on", open);
    if (open) { showHuman(false); input.focus(); }
  }
  function showHuman(open) {
    ctPanel.hidden = !open; ctFab.classList.toggle("on", open);
    if (open) showAI(false);
  }
  fab.onclick = () => showAI(panel.hidden);
  ctFab.onclick = () => showHuman(ctPanel.hidden);
  document.getElementById("close").onclick = () => showAI(false);
  document.getElementById("toHuman").onclick = e => { e.preventDefault(); showHuman(true); };
  document.getElementById("ctToAi").onclick = () => showAI(true);
  msgs.addEventListener("click", e => { if (e.target.classList.contains("handoff")) showHuman(true); });
  document.getElementById("chips").innerHTML = EXAMPLES.map(e => `<button type="button">${e}</button>`).join("");
  document.getElementById("chips").onclick = e => { if (e.target.tagName === "BUTTON") send(e.target.textContent); };
  document.getElementById("ask").onsubmit = e => { e.preventDefault(); if (input.value.trim()) send(input.value.trim()); };

  fetch("/api/info").then(r => r.json()).then(i => {
    if (!hasReply) mode.textContent = routingLabels[i.intent_provider] ?? routingLabels.legacy;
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
      if (routingLabels[out.routing]) {
        hasReply = true;
        mode.textContent = routingLabels[out.routing];
      }
      wait.remove();
      const answer = add("a", out.answer);
      const classifications = out.classifications ?? (out.classification ? [out.classification] : []);
      if (classifications.length) {
        const result = document.createElement("small");
        result.className = "classification";
        const provider = classifications[0].provider === "jeff" ? "Jeff" : "Jev";
        result.textContent = `${provider} 분류 · ${classifications.map(item => item.category).join(", ")}`;
        answer.appendChild(result);
        msgs.scrollTop = msgs.scrollHeight;
      }
      history.push({ role: "user", content: text }, { role: "assistant", content: out.answer });
      // 두 번 연속 이해하지 못하면 상담원 연결을 권한다.
      unsure = UNSURE.some(p => out.answer.startsWith(p)) ? unsure + 1 : 0;
      if (unsure >= 2) {
        const div = add("a", "원하시는 답을 찾기 어려우시면 상담원에게 물어보세요.");
        div.insertAdjacentHTML("beforeend", '<button type="button" class="handoff">상담원 연결(채널톡) →</button>');
        msgs.scrollTop = msgs.scrollHeight;
        unsure = 0;
      }
    } catch (e) { wait.remove(); add("a", "서버에 연결하지 못했어요."); }
  }
})();
