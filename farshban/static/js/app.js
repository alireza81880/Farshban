// احترام به Reduce Motion: انیمیشن‌های تزئینی خاموش می‌شوند.
(function () {
  var media = window.matchMedia("(prefers-reduced-motion: reduce)");
  function apply() {
    document.documentElement.dataset.motion = media.matches ? "still" : "on";
  }
  apply();
  if (media.addEventListener) {
    media.addEventListener("change", apply);
  } else if (media.addListener) {
    media.addListener(apply);
  }
  document.addEventListener("visibilitychange", function () {
    document.body.classList.toggle("idle", document.hidden);
  });
})();

// بهبود تدریجی: نمایش حالت loading هنگام ارسال فرم‌هایی که data-loading دارند.
document.addEventListener("submit", function (event) {
  var form = event.target;
  if (!(form instanceof HTMLFormElement) || !form.matches("[data-loading]")) {
    return;
  }
  var button = form.querySelector('button[type="submit"]');
  if (!button) {
    return;
  }
  button.dataset.originalText = button.textContent;
  button.textContent = "در حال بررسی…";
  button.classList.add("is-loading");
  button.setAttribute("aria-busy", "true");
});

// پیام toast را از URL پاک کن تا رفرش صفحه پیام قدیمی را دوباره نشان ندهد.
(function () {
  var url = new URL(window.location.href);
  if (!url.searchParams.has("toast")) {
    return;
  }
  url.searchParams.delete("toast");
  url.searchParams.delete("tone");
  url.searchParams.delete("undo");
  window.history.replaceState({}, "", url.pathname + url.search + url.hash);
})();

// بعد از back/forward مرورگر، دکمهٔ loading را به حالت اول برگردان.
window.addEventListener("pageshow", function () {
  document.querySelectorAll("[data-loading] button[type=submit]").forEach(function (button) {
    if (!button.dataset.originalText) {
      return;
    }
    button.textContent = button.dataset.originalText;
    button.removeAttribute("aria-busy");
    button.classList.remove("is-loading");
  });
});

// خطای شبکه/سرور در HTMX را به‌جای سکوت، کنار همان بخش نشان بده.
function showHtmxError(event) {
  var target = event.detail && event.detail.target;
  if (!target || target.querySelector(".htmx-error-toast")) {
    return;
  }
  var toast = document.createElement("div");
  toast.className = "toast toast-err htmx-error-toast";
  toast.setAttribute("role", "alert");
  toast.textContent = "ارتباط با سرور ناموفق بود؛ دوباره تلاش کنید.";
  target.prepend(toast);
}
document.addEventListener("htmx:responseError", showHtmxError);
document.addEventListener("htmx:sendError", showHtmxError);

// دکمه‌های preset بازهٔ تأمین: مقدار کف/سقف را پر می‌کنند (بدون نیاز به inline script).
document.addEventListener("click", function (event) {
  var target = event.target;
  if (!(target instanceof Element)) {
    return;
  }
  var button = target.closest("[data-preset-min]");
  if (!button) {
    return;
  }
  var form = button.closest("form");
  if (!form) {
    return;
  }
  var min = form.querySelector('input[name="lead_min"]');
  var max = form.querySelector('input[name="lead_max"]');
  if (min) {
    min.value = button.getAttribute("data-preset-min") || min.value;
  }
  if (max) {
    max.value = button.getAttribute("data-preset-max") || max.value;
  }
  var range = form.querySelector('input[name="kind"][value="range"]');
  if (range) {
    range.checked = true;
  }
});

// پیش‌نمایش زندهٔ نیاز نخ و مدیریت ردیف‌های فرم سفارش.
(function () {
  var form = document.getElementById("intake-form");
  if (!form) {
    return;
  }
  var rowsEl = document.getElementById("intake-rows");
  var template = document.getElementById("intake-row-template");
  var dataEl = document.getElementById("intake-data");
  if (!rowsEl || !template || !dataEl) {
    return;
  }

  var data = {};
  try {
    data = JSON.parse(dataEl.textContent || "{}");
  } catch (err) {
    data = {};
  }
  var yarnRates = data.yarn || {};
  var labels = data.labels || {};
  var weaveHours = typeof data.weave_hours === "number" ? data.weave_hours : null;
  var counter = rowsEl.querySelectorAll("[data-row]").length;

  function fa(value) {
    return Number(value).toLocaleString("fa-IR", { maximumFractionDigits: 1 });
  }

  function rowValues(row) {
    var qtyInput = row.querySelector('input[name="qty"]');
    var colorInput = row.querySelector("[data-color-input]");
    return {
      color: colorInput ? colorInput.value : "",
      qty: qtyInput ? parseInt(qtyInput.value, 10) || 0 : 0,
    };
  }

  function updateRow(row) {
    var values = rowValues(row);
    var preview = row.querySelector("[data-row-preview]");
    if (!preview) {
      return;
    }
    var rate = yarnRates[values.color];
    preview.textContent =
      rate == null
        ? "نیاز نخ: برای این رنگ نرخ نخ تعریف نشده است."
        : "نیاز نخ این ردیف: " +
          fa(rate * values.qty) +
          " کیلوگرم برای " +
          fa(values.qty) +
          " تخته";
  }

  function updateTotals() {
    var yarnByColor = {};
    var totalQty = 0;
    rowsEl.querySelectorAll("[data-row]").forEach(function (row) {
      var values = rowValues(row);
      totalQty += values.qty;
      if (!values.color) {
        return;
      }
      if (yarnRates[values.color] == null) {
        yarnByColor[values.color] = null;
      } else if (yarnByColor[values.color] !== null) {
        yarnByColor[values.color] =
          (yarnByColor[values.color] || 0) + yarnRates[values.color] * values.qty;
      }
    });

    var list = document.getElementById("preview-list");
    if (list) {
      list.innerHTML = "";
      var keys = Object.keys(yarnByColor);
      if (!keys.length) {
        var empty = document.createElement("li");
        empty.className = "muted";
        empty.textContent = "ردیفی برای محاسبه وجود ندارد.";
        list.appendChild(empty);
      }
      keys.forEach(function (color) {
        var item = document.createElement("li");
        var name = document.createElement("span");
        name.textContent = labels[color] || color;
        var value = document.createElement("bdi");
        value.className = "mono";
        value.textContent =
          yarnByColor[color] == null ? "نامشخص" : fa(yarnByColor[color]) + " کیلوگرم";
        item.appendChild(name);
        item.appendChild(value);
        list.appendChild(item);
      });
    }

    var weaveOut = document.getElementById("preview-weave");
    if (weaveOut) {
      weaveOut.textContent = weaveHours == null ? "نامشخص" : fa(weaveHours * totalQty);
    }
    var yarnOut = document.getElementById("preview-yarn");
    if (yarnOut) {
      var sum = 0;
      var unknown = false;
      Object.keys(yarnByColor).forEach(function (color) {
        if (yarnByColor[color] == null) {
          unknown = true;
        } else {
          sum += yarnByColor[color];
        }
      });
      yarnOut.textContent = unknown ? fa(sum) + "+" : fa(sum);
    }
  }

  function bindRow(row) {
    row.querySelectorAll('input[name^="color-"]').forEach(function (radio) {
      radio.addEventListener("change", function () {
        var hidden = row.querySelector("[data-color-input]");
        if (hidden) {
          hidden.value = radio.value;
        }
        row.querySelectorAll(".swatch").forEach(function (swatch) {
          swatch.classList.toggle("is-selected", swatch.contains(radio));
        });
        updateRow(row);
        updateTotals();
      });
    });
    row.querySelectorAll('input[name="qty"]').forEach(function (input) {
      input.addEventListener("input", function () {
        updateRow(row);
        updateTotals();
      });
    });
    var remove = row.querySelector("[data-remove-row]");
    if (remove) {
      remove.addEventListener("click", function () {
        if (rowsEl.querySelectorAll("[data-row]").length <= 1) {
          return;
        }
        row.remove();
        updateTotals();
      });
    }
    updateRow(row);
  }

  rowsEl.querySelectorAll("[data-row]").forEach(bindRow);

  var add = document.getElementById("add-row");
  if (add) {
    add.addEventListener("click", function () {
      var html = template.innerHTML.replace(/__INDEX__/g, String(counter++));
      var holder = document.createElement("div");
      holder.innerHTML = html.trim();
      var row = holder.firstElementChild;
      if (!row) {
        return;
      }
      rowsEl.appendChild(row);
      bindRow(row);
      updateTotals();
      var qty = row.querySelector('input[name="qty"]');
      if (qty) {
        qty.focus();
      }
    });
  }

  updateTotals();
})();

// ناوبری boost‌شدهٔ HTMX: shell ثابت می‌ماند و فقط main عوض می‌شود.
(function () {
  function syncActiveNavigation() {
    var path = window.location.pathname;
    document.querySelectorAll(".nav a.nav-item").forEach(function (link) {
      var url;
      try {
        url = new URL(link.href, window.location.origin);
      } catch (err) {
        return;
      }
      var href = link.getAttribute("href") || "";
      var active = href.charAt(0) === "#"
        ? window.location.hash === href
        : (url.pathname === "/" && path === "/") ||
          (url.pathname === "/orders/new" && path === "/orders/new") ||
          (url.pathname === "/lab" && path.indexOf("/lab") === 0) ||
          (url.pathname === "/audit" && path.indexOf("/audit") === 0) ||
          (url.pathname === "/settings" && path.indexOf("/settings") === 0);
      link.classList.toggle("is-active", active);
      if (active) {
        link.setAttribute("aria-current", "page");
      } else {
        link.removeAttribute("aria-current");
      }
    });
    var main = document.getElementById("main");
    if (main) {
      main.removeAttribute("aria-busy");
    }
  }

  document.addEventListener("htmx:beforeRequest", function (event) {
    if (event.target && event.target.closest(".nav")) {
      var main = document.getElementById("main");
      if (main) {
        main.setAttribute("aria-busy", "true");
      }
    }
  });
  document.addEventListener("htmx:afterSettle", syncActiveNavigation);
  window.addEventListener("popstate", syncActiveNavigation);
  window.addEventListener("hashchange", syncActiveNavigation);
})();

// ورودی‌های پارامتر آزمایشگاه پس از ۳۰۰ms مکث، محاسبهٔ دمو را اجرا می‌کنند.
(function () {
  var timers = new WeakMap();
  var pendingFocus = null;

  function scheduleCompute(event) {
    var input = event.target;
    if (!(input instanceof HTMLElement)) {
      return;
    }
    var form = input.closest("form[data-debounce-compute]");
    if (!form || !window.htmx || !input.matches("input, select, textarea")) {
      return;
    }
    if (timers.has(form)) {
      window.clearTimeout(timers.get(form));
    }
    timers.set(
      form,
      window.setTimeout(function () {
        if (!form.isConnected) {
          return;
        }
        form.dataset.debounceRequest = "true";
        window.htmx.trigger(form, "submit");
      }, 300),
    );
  }

  document.addEventListener("input", scheduleCompute);
  document.addEventListener("change", scheduleCompute);
  document.addEventListener("submit", function (event) {
    var form = event.target;
    if (form instanceof HTMLFormElement && timers.has(form)) {
      window.clearTimeout(timers.get(form));
      timers.delete(form);
    }
  });
  document.addEventListener("htmx:beforeRequest", function (event) {
    var form = event.target;
    if (!(form instanceof HTMLFormElement) || form.dataset.debounceRequest !== "true") {
      return;
    }
    var active = document.activeElement;
    if (active instanceof HTMLInputElement && form.contains(active)) {
      pendingFocus = { form: form, name: active.name, value: active.value };
    }
  });
  document.addEventListener("htmx:afterSettle", function () {
    if (!pendingFocus) {
      return;
    }
    var current = pendingFocus;
    pendingFocus = null;
    var replacement = document.querySelectorAll("form[data-debounce-compute]");
    replacement.forEach(function (form) {
      if (form.dataset.orderId !== current.form.dataset.orderId) {
        return;
      }
      var field = Array.from(form.elements).find(function (element) {
        return element.name === current.name;
      });
      if (field && field instanceof HTMLElement) {
        field.focus({ preventScroll: true });
        if (field instanceof HTMLInputElement && field.type !== "number") {
          try {
            var cursor = Math.min(current.value.length, field.value.length);
            field.setSelectionRange(cursor, cursor);
          } catch (error) {
            // Some input types do not support text selection.
          }
        }
      }
    });
    document.querySelectorAll("form[data-debounce-compute]").forEach(function (form) {
      delete form.dataset.debounceRequest;
    });
  });
})();

// منوی موبایل: باز/بسته با دکمه، بسته‌شدن با backdrop، Escape و انتخاب لینک.
(function () {
  var toggle = document.querySelector("[data-nav-toggle]");
  var nav = document.getElementById("primary-nav");
  var backdrop = document.querySelector("[data-nav-backdrop]");
  if (!toggle || !nav) {
    return;
  }
  function setOpen(open) {
    nav.classList.toggle("is-open", open);
    if (backdrop) {
      backdrop.hidden = !open;
    }
    toggle.setAttribute("aria-expanded", open ? "true" : "false");
    document.body.classList.toggle("nav-open", open);
  }
  toggle.addEventListener("click", function () {
    setOpen(!nav.classList.contains("is-open"));
  });
  if (backdrop) {
    backdrop.addEventListener("click", function () {
      setOpen(false);
    });
  }
  document.addEventListener("keydown", function (event) {
    if (event.key === "Escape") {
      setOpen(false);
    }
  });
  nav.addEventListener("click", function (event) {
    if (event.target instanceof Element && event.target.closest("a")) {
      setOpen(false);
    }
  });
})();

// skeleton کوتاه هنگام تعویض نما با HTMX تا حس گیرکردن نباشد.
(function () {
  function mainEl() {
    return document.getElementById("main");
  }
  function show() {
    var el = mainEl();
    if (!el || el.querySelector(".view-skeleton")) {
      return;
    }
    var box = document.createElement("div");
    box.className = "view-skeleton";
    box.setAttribute("aria-hidden", "true");
    ["skeleton-line", "skeleton-line short", "skeleton-block"].forEach(function (name) {
      var span = document.createElement("span");
      span.className = name;
      box.appendChild(span);
    });
    el.prepend(box);
  }
  function hide() {
    var el = mainEl();
    if (el) {
      el.querySelectorAll(".view-skeleton").forEach(function (node) {
        node.remove();
      });
    }
  }
  document.addEventListener("htmx:beforeRequest", function (event) {
    if (event.target && event.target.closest && event.target.closest(".nav")) {
      show();
    }
  });
  document.addEventListener("htmx:afterSettle", hide);
  document.addEventListener("htmx:afterRequest", hide);
})();
