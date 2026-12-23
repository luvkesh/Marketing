/**
 * The page's first script, for presses made before the page is ready (a slow phone).
 *
 * Until React has hydrated an ActionForm, the browser posts it by itself (the form names its
 * server action, components/action-form.tsx). Three things went wrong there (rough-conditions
 * hunt t2-1, t2-2, t2-3):
 *
 * - Each further press while the answer was on its way was one more POST, and the server ran
 *   every one (three replies to one customer). The first press marks the form as sent
 *   (`aria-busy`, which the library's styles show) and later presses on it are not sent.
 * - Refresh on the page the server answered with sent the form again ("Confirm Form
 *   Resubmission"). Replacing the history entry with the same address turns it into a plain
 *   page view, so Refresh, Back and Forward only show the page.
 * - The page the server answered with shows the form empty: when the save did not go
 *   through ("Confirm it's you", or refused), what was typed was gone. The press hands the
 *   fields to /form-resume (sealed, httpOnly cookies, never the browser's storage), and the
 *   form takes them back when its answer was not a success.
 *
 * Plain ES5 in a string, run before anything else on the page: it must work where nothing
 * else has loaded yet. Presses React has handled (`defaultPrevented`) are left alone.
 */
export const EARLY_PRESS_SCRIPT = `(function () {
  try {
    if (window.history.state === null) window.history.replaceState(null, "", window.location.href);
  } catch (e) {}
  window.addEventListener("pageshow", function (event) {
    if (!event.persisted) return;
    var sent = document.querySelectorAll("form[data-early-sent]");
    for (var i = 0; i < sent.length; i++) {
      sent[i].removeAttribute("data-early-sent");
      sent[i].removeAttribute("aria-busy");
    }
  });
  window.addEventListener("submit", function (event) {
    var form = event.target;
    if (!form || form.tagName !== "FORM" || !form.hasAttribute("data-action-form")) return;
    if (event.defaultPrevented || String(form.method).toLowerCase() !== "post") return;
    if (form.hasAttribute("data-early-sent")) {
      event.preventDefault();
      return;
    }
    form.setAttribute("data-early-sent", "1");
    form.setAttribute("aria-busy", "true");
    try {
      var values = [];
      var hidden = [];
      var files = false;
      var data = event.submitter ? new FormData(form, event.submitter) : new FormData(form);
      data.forEach(function (value, name) {
        if (typeof value === "string") values.push([name, value]);
        else if (value && value.size) files = true;
      });
      var inputs = form.querySelectorAll('input[type="hidden"][name]');
      for (var i = 0; i < inputs.length; i++) hidden.push([inputs[i].name, inputs[i].value]);
      window.fetch("/form-resume", {
        method: "POST",
        keepalive: true,
        credentials: "same-origin",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({
          early: {
            path: window.location.pathname,
            mark: form.getAttribute("data-action-form"),
            values: values.slice(0, 200),
            hidden: hidden.slice(0, 200),
            files: files
          }
        })
      }).catch(function () {});
    } catch (e) {}
  });
})();`;
