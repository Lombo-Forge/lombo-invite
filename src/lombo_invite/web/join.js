"use strict";
/* The join page. The address is .../join/<code>; the API is ../api/join relative to it, so the app also works
   under a path of a reverse proxy. The server checks everything again and has the last word. */
(function () {
  const $ = (id) => document.getElementById(id);
  const code = decodeURIComponent(location.pathname.replace(/\/+$/, "").split("/").pop());
  const api = new URL("../api/join", location.href).pathname;
  const steps = [...document.querySelectorAll(".step")];
  const dots = [...document.querySelectorAll("#dots li")];
  const order = ["0", "1", "2", "3", "4"];
  let cur = "loading", avatar = null, avList = [], pin = { min_length: 6, max_length: 12, digits_only: true }, sending = false;

  async function call(method, path, body) {
    const r = await fetch(api + path, {
      method, cache: "no-store", credentials: "omit",
      headers: body ? { "Content-Type": "application/json" } : {},
      body: body ? JSON.stringify(body) : undefined,
    });
    let data = {};
    try { data = await r.json(); } catch (e) { /* not JSON: keep the status */ }
    if (!r.ok) { const e = new Error(data.message || "Something went wrong (" + r.status + ")."); e.status = r.status; e.field = data.field; throw e; }
    return data;
  }

  function show(n) {
    cur = n;
    steps.forEach((s) => { s.hidden = s.dataset.step !== n; });
    const i = order.indexOf(n);
    $("dots").style.visibility = i < 0 ? "hidden" : "visible";
    dots.forEach((d, j) => d.classList.toggle("on", j <= i));
    const sec = steps.find((s) => s.dataset.step === n);
    const target = sec.querySelector("input") || sec.querySelector("h1");
    if (target && n !== "loading") target.focus({ preventScroll: false });
    if (n === "4") $("meAv").replaceChildren(picture(avatar));
  }
  document.querySelectorAll("[data-next]").forEach((b) => b.addEventListener("click", () => show(order[order.indexOf(cur) + 1])));
  document.querySelectorAll("[data-back]").forEach((b) => b.addEventListener("click", () => show(order[order.indexOf(cur) - 1])));

  /* name: the same rule as the server (core.check_name), which also checks names already taken */
  const name = $("name");
  name.addEventListener("input", () => {
    const v = name.value.trim();
    let msg = "Letters and digits only, 3 to 24.", cls = "", ok = false;
    $("nameErr").hidden = true;
    if (v && !/^[A-Za-z0-9]+$/.test(v)) { msg = "Letters and digits only (no spaces)."; cls = "bad"; }
    else if (v && v.length < 3) { msg = "At least 3 characters."; cls = "bad"; }
    else if (v) { msg = "Looks good."; cls = "good"; ok = true; }
    $("nameHint").textContent = msg; $("nameHint").className = "hint " + cls; $("nameNext").disabled = !ok;
  });
  name.addEventListener("keydown", (e) => { if (e.key === "Enter" && !$("nameNext").disabled) $("nameNext").click(); });

  /* PIN: the same rules as core.check_pin */
  const p1 = $("pin1"), p2 = $("pin2");
  function weak(p) {
    if (new Set(p).size <= 1) return true;
    if (!/^\d+$/.test(p)) return false;
    const d = [...p].map(Number);
    return d.every((x, i) => i === 0 || x - d[i - 1] === 1) || d.every((x, i) => i === 0 || d[i - 1] - x === 1);
  }
  function checkPin() {
    const a = p1.value, b = p2.value, word = pin.digits_only ? "digits" : "characters";
    let msg = pin.digits_only ? "Digits only." : "", cls = "", ok = false;
    $("pinErr").hidden = true;
    if (a && pin.digits_only && !/^\d+$/.test(a)) { msg = "Digits only."; cls = "bad"; }
    else if (a && a.length < pin.min_length) { msg = "At least " + pin.min_length + " " + word + "."; cls = "bad"; }
    else if (a && weak(a)) { msg = "Come on, make it harder than that."; cls = "bad"; }
    else if (a && b && a !== b) { msg = "The two don't match."; cls = "bad"; }
    else if (a && b) { msg = "They match."; cls = "good"; ok = true; }
    else if (a) { msg = "Type it again below."; }
    $("pinHint").textContent = msg; $("pinHint").className = "hint " + cls; $("pinNext").disabled = !ok;
  }
  p1.addEventListener("input", checkPin); p2.addEventListener("input", checkPin);
  p2.addEventListener("keydown", (e) => { if (e.key === "Enter" && !$("pinNext").disabled) $("pinNext").click(); });

  /* pictures: a radio group, arrow keys move the choice */
  function picture(id) {
    const a = avList.find((x) => x.id === id);
    if (!a) return document.createTextNode("");
    const img = new Image(); img.src = a.thumb; img.alt = ""; return img;
  }
  function pick(i, focus) {
    const box = $("avs");
    avatar = avList[i].id;
    [...box.children].forEach((x, j) => { x.setAttribute("aria-checked", j === i ? "true" : "false"); x.tabIndex = j === i ? 0 : -1; });
    if (focus) box.children[i].focus();
  }
  function drawAvatars() {
    const box = $("avs"); box.replaceChildren();
    avList.forEach((a, i) => {
      const b = document.createElement("button");
      b.type = "button"; b.className = "av"; b.setAttribute("role", "radio"); b.setAttribute("aria-label", a.name);
      b.appendChild(picture(a.id));
      b.addEventListener("click", () => pick(i, false));
      b.addEventListener("keydown", (e) => {
        const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key];
        if (step) { e.preventDefault(); pick((i + step + avList.length) % avList.length, true); }
      });
      box.appendChild(b);
    });
    if (avList.length) pick(Math.floor(Math.random() * avList.length), false);  // one is picked to start with
  }

  $("finish").addEventListener("click", async () => {
    if (sending) return;
    sending = true; $("finish").disabled = true; $("sendErr").hidden = true;
    const nm = name.value.trim();
    try {
      const r = await call("POST", "", { code, name: nm, pin: p1.value, avatar });
      $("hi").textContent = "Welcome, " + r.name;
      $("doneSub").textContent = r.picture_set || !avatar ? "Your account is ready." : "Your account is ready (the picture didn't stick; you can set one later).";
      p1.value = p2.value = "";
      show("4");
    } catch (e) {
      if (e.status === 404) show("invalid");
      else if (e.status === 422 && e.field === "name") { show("1"); $("nameHint").textContent = ""; $("nameErr").textContent = e.message; $("nameErr").hidden = false; }
      else if (e.status === 422 && e.field === "pin") { show("2"); $("pinHint").textContent = ""; $("pinErr").textContent = e.message; $("pinErr").hidden = false; }
      else { $("sendErr").textContent = e.status ? e.message : "No connection. Check your network and press the button again."; $("sendErr").hidden = false; }
    } finally { sending = false; $("finish").disabled = false; }
  });

  /* start: only the server's 404 means the link is bad; anything else is not the link's fault */
  async function load() {
    show("loading");
    try {
      const r = await call("GET", "/" + encodeURIComponent(code));
      pin = r.pin || pin;
      document.querySelectorAll(".site").forEach((s) => { s.textContent = r.site_name || "Jellyfin"; });
      document.title = "Join " + (r.site_name || "Jellyfin");
      if (r.welcome) { $("welcome").textContent = r.welcome; $("welcome").hidden = false; }
      if (r.uses > 1) $("usesNote").textContent = "This invite link works for up to " + r.uses + " people.";
      const word = pin.digits_only ? "PIN" : "password";
      document.querySelectorAll(".pinword").forEach((s) => { s.textContent = word; });
      $("pinRule").textContent = "At least " + pin.min_length + (pin.digits_only ? " digits." : " characters.");
      $("pinHint").textContent = pin.digits_only ? "Digits only." : "";
      [p1, p2].forEach((p) => { p.maxLength = pin.max_length; p.inputMode = pin.digits_only ? "numeric" : "text"; });
      if (r.jellyfin_url) { $("open").href = r.jellyfin_url; $("open").textContent = "Open " + (r.site_name || "Jellyfin"); $("links").hidden = false; }
      avList = r.avatars || [];
      drawAvatars();
      show("0");
    } catch (e) {
      if (e.status === 429) $("offlineText").textContent = e.message;
      show(e.status === 404 ? "invalid" : "offline");
    }
  }
  $("retry").addEventListener("click", load);
  load();
})();
