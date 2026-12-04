/* A new entry starts a new round. Only links opened by the Demo carry it forward. */
const DemoRun = (() => {
  const url = new URL(location.href);
  const incoming = url.searchParams.get("demo-run");
  const linkMode = url.searchParams.get("demo-link");
  const roundPrefix = "habitat-round-";
  const roundKey = "habitat-current-round";
  const ownerKey = "habitat-round-owner";
  const joining = incoming && incoming === sessionStorage.getItem(roundKey) &&
    localStorage.getItem(roundPrefix + incoming + ":active") === "1";
  const id = joining ? incoming : crypto.randomUUID();
  const ownsRound = !joining || (!linkMode && sessionStorage.getItem(ownerKey) === "1");
  const prefix = roundPrefix + id + ":";
  const activeKey = prefix + "active";
  let navigating = false;

  if (!joining || linkMode === "account") {
    sessionStorage.removeItem("habitat-login");
    sessionStorage.removeItem("habitat-demo-user");
    sessionStorage.removeItem("habitat-enter-after-write");
  }
  sessionStorage.setItem(roundKey, id);
  sessionStorage.setItem(ownerKey, ownsRound ? "1" : "0");
  if (!joining) localStorage.setItem(activeKey, "1");
  if (incoming) {
    url.searchParams.delete("demo-run");
    url.searchParams.delete("demo-link");
    // Keep the public URL clean so refreshes and copied addresses start a new round.
    history.replaceState(history.state, "", url);
  }

  function key(name) {
    return prefix + name;
  }
  function linkedUrl(href, mode) {
    const destination = new URL(href, location.href);
    destination.searchParams.set("demo-run", id);
    if (mode) destination.searchParams.set("demo-link", mode);
    return destination.href;
  }
  function navigate(href, replace = false) {
    navigating = true;
    if (replace) location.replace(linkedUrl(href));
    else location.assign(linkedUrl(href));
  }

  document.addEventListener("click", function (event) {
    const link = event.target.closest("a[href]");
    if (!link || link.hasAttribute("download") || event.defaultPrevented ||
        event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    const target = new URL(link.href);
    if (target.origin !== url.origin || target.protocol !== url.protocol ||
        !["demo.html", "gateway.html"].some(name => target.pathname === new URL(name, url).pathname)) return;
    event.preventDefault();
    if (link.target === "_blank") {
      window.open(linkedUrl(target, link.hasAttribute("data-demo-account") ? "account" : "popup"), "_blank");
    } else {
      navigate(target);
    }
  });

  window.addEventListener("pagehide", function () {
    if (!ownsRound || navigating) return;
    for (let index = localStorage.length - 1; index >= 0; index--) {
      const name = localStorage.key(index);
      if (name?.startsWith(prefix) && name !== activeKey) localStorage.removeItem(name);
    }
    localStorage.removeItem(activeKey);
  });
  window.addEventListener("pageshow", function (event) {
    if (event.persisted) location.reload();
  });
  window.addEventListener("storage", function (event) {
    if (event.key === activeKey && event.newValue === null) location.reload();
  });

  return { key, navigate };
})();
