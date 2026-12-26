// Local-only client-side guide search. Keeps queries out of URLs, analytics, and network requests.
(() => {
  const input = document.getElementById("guide-search-input");
  const chips = Array.from(document.querySelectorAll("[data-guide-filter]"));
  const clearBtn = document.getElementById("guide-clear-filters");
  const status = document.getElementById("guide-search-count");
  const noResults = document.getElementById("guide-no-results");
  const items = Array.from(document.querySelectorAll("[data-guide-item]"));
  if (!input || !items.length) return;

  let activeFilter = "";

  function apply() {
    const query = input.value.trim().toLowerCase();
    let visible = 0;
    items.forEach(item => {
      const cats = (item.dataset.categories || "").toLowerCase().split(/\s+/).filter(Boolean);
      const haystack = (item.dataset.keywords + " " + item.textContent).toLowerCase();
      const matchCat = !activeFilter || cats.includes(activeFilter);
      const matchQuery = !query || query.split(/\s+/).every(token => haystack.includes(token));
      const show = matchCat && matchQuery;
      item.hidden = !show;
      if (show) visible += 1;
    });
    if (status) {
      status.textContent = "Showing " + visible + " of " + items.length + " guide" + (items.length === 1 ? "" : "s") + ".";
    }
    if (noResults) {
      noResults.hidden = visible > 0;
    }
    if (clearBtn) {
      clearBtn.hidden = !query && !activeFilter;
    }
  }

  input.addEventListener("input", apply);
  chips.forEach(chip => {
    chip.addEventListener("click", () => {
      const value = chip.dataset.guideFilter || "";
      activeFilter = activeFilter === value ? "" : value;
      chips.forEach(c => c.setAttribute("aria-pressed", String(c.dataset.guideFilter === activeFilter)));
      apply();
    });
  });
  if (clearBtn) {
    clearBtn.addEventListener("click", () => {
      input.value = "";
      activeFilter = "";
      chips.forEach(c => c.setAttribute("aria-pressed", "false"));
      apply();
      input.focus();
    });
  }
  apply();
})();
