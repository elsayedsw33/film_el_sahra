(function () {
  "use strict";

  var I18N = window.FILM_I18N;
  var LANG_STORAGE_KEY = "film_el_sahra_lang";
  var SAVED_STORAGE_KEY = "film_el_sahra_saved_v1";
  var SEEN_MAX = 300;
  var TMDB_POSTER_ORIGIN = "https://image.tmdb.org/";
  var TMDB_W500_PREFIX = "https://image.tmdb.org/t/p/w500";
  var POSTER_PATH_RE = /^\/[A-Za-z0-9_.-]+\.(jpg|jpeg|png|webp)$/;

  var state = {
    lang: loadLang(),
    mode: "mood",
    type: "movie",
    moods: [],
    chosenTitle: null,
    suggestions: [],
    highlightIndex: -1,
    filters: {
      time: null,
      min_rating: null,
      era: "any",
      language: "any",
      excluded_genres: [],
    },
    seen: [],
    saved: loadSaved(),
    savedOpen: false,
    loading: false,
    lastSurprise: false,
    lastCards: [],
  };

  var searchTimer = null;
  var searchController = null;

  var els = {
    metaDesc: document.getElementById("meta-description"),
    langToggle: document.getElementById("lang-toggle"),
    savedToggle: document.getElementById("saved-toggle"),
    appTitle: document.getElementById("app-title"),
    appTagline: document.getElementById("app-tagline"),
    modeMood: document.getElementById("mode-mood"),
    modeSimilar: document.getElementById("mode-similar"),
    typeHeading: document.getElementById("type-heading"),
    typeGroup: document.getElementById("type-group"),
    moodPanel: document.getElementById("mood-panel"),
    moodHeading: document.getElementById("mood-heading"),
    moodLimitNote: document.getElementById("mood-limit-note"),
    moodChips: document.getElementById("mood-chips"),
    similarPanel: document.getElementById("similar-panel"),
    similarLabel: document.getElementById("similar-label"),
    similarInput: document.getElementById("similar-input"),
    similarListbox: document.getElementById("similar-listbox"),
    similarHint: document.getElementById("similar-hint"),
    chosenChip: document.getElementById("chosen-chip"),
    chosenLabel: document.getElementById("chosen-label"),
    clearChosenBtn: document.getElementById("clear-chosen-btn"),
    filtersPanel: document.getElementById("filters-panel"),
    filtersLabel: document.getElementById("filters-label"),
    filtersBadge: document.getElementById("filters-badge"),
    timeFilterGroup: document.getElementById("time-filter-group"),
    timeLabel: document.getElementById("time-label"),
    timeBothNote: document.getElementById("time-both-note"),
    timeOptions: document.getElementById("time-options"),
    ratingLabel: document.getElementById("rating-label"),
    ratingOptions: document.getElementById("rating-options"),
    eraLabel: document.getElementById("era-label"),
    eraOptions: document.getElementById("era-options"),
    langLabel: document.getElementById("lang-label"),
    originLangSelect: document.getElementById("origin-lang-select"),
    excludeLabel: document.getElementById("exclude-label"),
    excludeGenres: document.getElementById("exclude-genres"),
    actionsPanel: document.getElementById("actions-panel"),
    findBtn: document.getElementById("find-btn"),
    surpriseBtn: document.getElementById("surprise-btn"),
    statusBox: document.getElementById("status-box"),
    statusMessage: document.getElementById("status-message"),
    retryBtn: document.getElementById("retry-btn"),
    skeletonGrid: document.getElementById("skeleton-grid"),
    cardsGrid: document.getElementById("cards-grid"),
    moreActions: document.getElementById("more-actions"),
    differentBtn: document.getElementById("different-btn"),
    savedPanel: document.getElementById("saved-panel"),
    savedHeading: document.getElementById("saved-heading"),
    savedCloseBtn: document.getElementById("saved-close-btn"),
    savedEmpty: document.getElementById("saved-empty"),
    savedList: document.getElementById("saved-list"),
    privacyLine: document.getElementById("privacy-line"),
  };

  function t(key) {
    var dict = I18N.strings[state.lang] || I18N.strings.ar;
    return dict[key] || key;
  }

  function loadLang() {
    try {
      var saved = window.localStorage.getItem(LANG_STORAGE_KEY);
      return saved === "en" ? "en" : "ar";
    } catch (_err) {
      return "ar";
    }
  }

  function saveLang(lang) {
    try {
      window.localStorage.setItem(LANG_STORAGE_KEY, lang);
    } catch (_err) {
      // Storage unavailable; keep working in memory.
    }
  }

  function validateSavedItem(raw) {
    if (!raw || typeof raw !== "object") return null;
    if (raw.media_type !== "movie" && raw.media_type !== "tv") return null;
    if (!Number.isInteger(raw.id) || raw.id <= 0 || raw.id > 9999999999) return null;
    if (typeof raw.title !== "string" || !raw.title.trim()) return null;

    var year = null;
    if (raw.year !== null && raw.year !== undefined) {
      if (!Number.isInteger(raw.year) || raw.year < 1800 || raw.year > 2200) return null;
      year = raw.year;
    }

    var posterPath = null;
    if (raw.poster_path !== null && raw.poster_path !== undefined) {
      if (typeof raw.poster_path !== "string" || !POSTER_PATH_RE.test(raw.poster_path)) {
        return null;
      }
      posterPath = raw.poster_path;
    }

    return {
      media_type: raw.media_type,
      id: raw.id,
      title: raw.title.trim(),
      year: year,
      poster_path: posterPath,
    };
  }

  function loadSaved() {
    try {
      var raw = window.localStorage.getItem(SAVED_STORAGE_KEY);
      if (!raw) return [];
      var parsed = JSON.parse(raw);
      if (!Array.isArray(parsed)) return [];
      var clean = [];
      for (var i = 0; i < parsed.length; i += 1) {
        var item = validateSavedItem(parsed[i]);
        if (item) clean.push(item);
      }
      return clean;
    } catch (_err) {
      return [];
    }
  }

  function persistSaved() {
    try {
      window.localStorage.setItem(SAVED_STORAGE_KEY, JSON.stringify(state.saved));
    } catch (_err) {
      // Storage unavailable; keep working in memory.
    }
  }

  function extractPosterPath(posterUrl) {
    if (typeof posterUrl !== "string") return null;
    if (posterUrl.indexOf(TMDB_W500_PREFIX) !== 0) return null;
    var suffix = posterUrl.slice(TMDB_W500_PREFIX.length);
    return POSTER_PATH_RE.test(suffix) ? suffix : null;
  }

  function isSaved(mediaType, id) {
    for (var i = 0; i < state.saved.length; i += 1) {
      if (state.saved[i].media_type === mediaType && state.saved[i].id === id) {
        return true;
      }
    }
    return false;
  }

  function toggleSavedCard(card) {
    var idx = -1;
    for (var i = 0; i < state.saved.length; i += 1) {
      if (state.saved[i].media_type === card.media_type && state.saved[i].id === card.id) {
        idx = i;
        break;
      }
    }
    if (idx !== -1) {
      state.saved.splice(idx, 1);
    } else {
      state.saved.unshift({
        media_type: card.media_type,
        id: card.id,
        title: card.title || "",
        year: typeof card.year === "number" ? card.year : null,
        poster_path: extractPosterPath(card.poster_url),
      });
    }
    persistSaved();
    renderSavedList();
    refreshSaveButtons();
  }

  function removeSavedItem(mediaType, id) {
    state.saved = state.saved.filter(function (item) {
      return !(item.media_type === mediaType && item.id === id);
    });
    persistSaved();
    renderSavedList();
    refreshSaveButtons();
  }

  function refreshSaveButtons() {
    var btns = els.cardsGrid.querySelectorAll("[data-save-key]");
    for (var i = 0; i < btns.length; i += 1) {
      var btn = btns[i];
      var parts = btn.dataset.saveKey.split(":");
      var saved = isSaved(parts[0], parseInt(parts[1], 10));
      btn.classList.toggle("is-saved", saved);
      btn.setAttribute("aria-pressed", saved ? "true" : "false");
      btn.textContent = saved ? t("savedActiveBtn") : t("saveBtn");
    }
  }

  function renderSavedList() {
    els.savedToggle.textContent = t("savedToggle").replace("{n}", String(state.saved.length));
    clearChildren(els.savedList);
    els.savedEmpty.classList.toggle("is-hidden", state.saved.length > 0);

    for (var i = 0; i < state.saved.length; i += 1) {
      var item = state.saved[i];
      var row = document.createElement("div");
      row.className = "saved-row";

      if (item.poster_path) {
        var img = document.createElement("img");
        img.className = "saved-poster";
        img.src = TMDB_W500_PREFIX + item.poster_path;
        img.alt = item.title;
        img.loading = "lazy";
        row.appendChild(img);
      } else {
        var ph = document.createElement("div");
        ph.className = "suggestion-thumb-ph";
        ph.textContent = "\uD83C\uDFAC";
        row.appendChild(ph);
      }

      var info = document.createElement("div");
      info.className = "saved-info";
      var titleEl = document.createElement("p");
      titleEl.className = "saved-title";
      titleEl.textContent = item.title;
      var metaEl = document.createElement("span");
      metaEl.className = "saved-meta";
      var typeLabel = item.media_type === "tv" ? t("badgeTv") : t("badgeMovie");
      metaEl.textContent = item.year ? typeLabel + " \u2022 " + String(item.year) : typeLabel;
      info.appendChild(titleEl);
      info.appendChild(metaEl);

      var removeBtn = document.createElement("button");
      removeBtn.type = "button";
      removeBtn.className = "btn btn-secondary";
      removeBtn.textContent = t("removeBtn");
      removeBtn.dataset.removeType = item.media_type;
      removeBtn.dataset.removeId = String(item.id);

      row.appendChild(info);
      row.appendChild(removeBtn);
      els.savedList.appendChild(row);
    }
  }

  function clearChildren(node) {
    while (node.firstChild) {
      node.removeChild(node.firstChild);
    }
  }

  function resetSeen() {
    state.seen = [];
  }

  function recordSeen(cards) {
    for (var i = 0; i < cards.length; i += 1) {
      var card = cards[i];
      var key = card.media_type + ":" + String(card.id);
      if (state.seen.indexOf(key) === -1) {
        if (state.seen.length >= SEEN_MAX) {
          state.seen.shift();
        }
        state.seen.push(key);
      }
    }
  }

  function renderMoodChips() {
    clearChildren(els.moodChips);
    var atLimit = state.moods.length >= 3;
    for (var i = 0; i < I18N.moods.length; i += 1) {
      var mood = I18N.moods[i];
      var selected = state.moods.indexOf(mood.id) !== -1;
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "chip" + (selected ? " is-active" : "");
      btn.dataset.moodId = mood.id;
      btn.setAttribute("aria-pressed", selected ? "true" : "false");
      btn.disabled = !selected && atLimit;
      btn.textContent = mood[state.lang];
      els.moodChips.appendChild(btn);
    }
    els.moodLimitNote.textContent = atLimit ? t("moodLimitReached") : "";
  }

  function renderExcludeGenres() {
    clearChildren(els.excludeGenres);
    for (var i = 0; i < I18N.excludeGenres.length; i += 1) {
      var genre = I18N.excludeGenres[i];
      var selected = state.filters.excluded_genres.indexOf(genre.id) !== -1;
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "chip" + (selected ? " is-active" : "");
      btn.dataset.genreId = String(genre.id);
      btn.setAttribute("aria-pressed", selected ? "true" : "false");
      btn.textContent = genre[state.lang];
      els.excludeGenres.appendChild(btn);
    }
  }

  function updateFilterBadge() {
    var count = 0;
    if (state.type !== "tv" && state.filters.time !== null) count += 1;
    if (state.filters.min_rating !== null) count += 1;
    if (state.filters.era !== "any") count += 1;
    if (state.filters.language !== "any") count += 1;
    if (state.filters.excluded_genres.length > 0) count += 1;

    if (count > 0) {
      els.filtersBadge.textContent = t("filtersActiveCount").replace("{n}", String(count));
      els.filtersBadge.classList.remove("is-hidden");
    } else {
      els.filtersBadge.classList.add("is-hidden");
    }
  }

  function updateTypeUI() {
    var buttons = els.typeGroup.querySelectorAll("[data-type]");
    for (var i = 0; i < buttons.length; i += 1) {
      var btn = buttons[i];
      var active = btn.dataset.type === state.type;
      btn.classList.toggle("is-active", active);
      btn.setAttribute("aria-pressed", active ? "true" : "false");
    }

    if (state.type === "tv") {
      els.timeFilterGroup.classList.add("is-hidden");
      state.filters.time = null;
      syncChipGroup(els.timeOptions, "time", "");
    } else {
      els.timeFilterGroup.classList.remove("is-hidden");
      els.timeBothNote.classList.toggle("is-hidden", state.type !== "both");
    }
    updateFilterBadge();
  }

  function updateModeUI() {
    var isMood = state.mode === "mood";
    els.modeMood.classList.toggle("is-active", isMood);
    els.modeMood.setAttribute("aria-selected", isMood ? "true" : "false");
    els.modeSimilar.classList.toggle("is-active", !isMood);
    els.modeSimilar.setAttribute("aria-selected", !isMood ? "true" : "false");

    els.moodPanel.classList.toggle("is-hidden", !isMood);
    els.similarPanel.classList.toggle("is-hidden", isMood);
  }

  function syncChipGroup(container, dataKey, activeValue) {
    var chips = container.querySelectorAll("[data-" + dataKey + "]");
    for (var i = 0; i < chips.length; i += 1) {
      var chip = chips[i];
      var active = chip.dataset[dataKey] === activeValue;
      chip.classList.toggle("is-active", active);
      chip.setAttribute("aria-pressed", active ? "true" : "false");
    }
  }

  function renderChosenChip() {
    if (!state.chosenTitle) {
      els.chosenChip.classList.add("is-hidden");
      els.chosenLabel.textContent = "";
      return;
    }
    var item = state.chosenTitle;
    var badge = item.media_type === "tv" ? t("badgeTv") : t("badgeMovie");
    var label = item.title + (item.year ? " (" + String(item.year) + ")" : "") + " \u2022 " + badge;
    els.chosenLabel.textContent = label;
    els.chosenChip.classList.remove("is-hidden");
  }

  function applyLanguage() {
    document.documentElement.lang = state.lang;
    document.documentElement.dir = state.lang === "ar" ? "rtl" : "ltr";
    document.title = t("pageTitle");
    if (els.metaDesc) {
      els.metaDesc.setAttribute("content", t("metaDescription"));
    }

    els.appTitle.textContent = t("appTitle");
    els.appTagline.textContent = t("appTagline");
    els.langToggle.textContent = t("langToggle");
    els.modeMood.textContent = t("modeMood");
    els.modeSimilar.textContent = t("modeSimilar");
    els.typeHeading.textContent = t("typeHeading");

    var typeMap = { movie: "typeMovie", tv: "typeTv", both: "typeBoth" };
    var typeBtns = els.typeGroup.querySelectorAll("[data-type]");
    for (var i = 0; i < typeBtns.length; i += 1) {
      typeBtns[i].textContent = t(typeMap[typeBtns[i].dataset.type]);
    }

    els.moodHeading.textContent = t("moodHeading");
    els.similarLabel.textContent = t("similarLabel");
    els.similarInput.placeholder = t("similarInputPlaceholder");
    els.filtersLabel.textContent = t("filtersLabel");
    els.timeLabel.textContent = t("timeLabel");
    els.timeBothNote.textContent = t("timeBothNote");

    var timeMap = { "": "timeAny", short: "timeShort", medium: "timeMedium", long: "timeLong" };
    var timeBtns = els.timeOptions.querySelectorAll("[data-time]");
    for (var j = 0; j < timeBtns.length; j += 1) {
      timeBtns[j].textContent = t(timeMap[timeBtns[j].dataset.time]);
    }

    els.ratingLabel.textContent = t("ratingLabel");
    els.ratingOptions.querySelector('[data-rating=""]').textContent = t("ratingAny");

    els.eraLabel.textContent = t("eraLabel");
    var eraMap = { any: "eraAny", recent: "eraRecent", old: "eraOld" };
    var eraBtns = els.eraOptions.querySelectorAll("[data-era]");
    for (var k = 0; k < eraBtns.length; k += 1) {
      eraBtns[k].textContent = t(eraMap[eraBtns[k].dataset.era]);
    }

    els.langLabel.textContent = t("originLangLabel");
    var originMap = {
      any: "originLangAny",
      ar: "originLangAr",
      en: "originLangEn",
      ko: "originLangKo",
      tr: "originLangTr",
      hi: "originLangHi",
      es: "originLangEs",
      fr: "originLangFr",
      ja: "originLangJa",
    };
    var opts = els.originLangSelect.options;
    for (var m = 0; m < opts.length; m += 1) {
      opts[m].textContent = t(originMap[opts[m].value]);
    }

    els.excludeLabel.textContent = t("excludeLabel");
    els.findBtn.textContent = t("findBtn");
    els.surpriseBtn.textContent = t("surpriseBtn");
    els.differentBtn.textContent = t("differentBtn");
    els.retryBtn.textContent = t("retryBtn");
    els.savedHeading.textContent = t("savedHeading");
    els.savedCloseBtn.textContent = t("savedClose");
    els.savedEmpty.textContent = t("savedEmpty");
    els.privacyLine.textContent = t("privacyLine");

    renderMoodChips();
    renderExcludeGenres();
    renderChosenChip();
    renderSavedList();
    refreshSaveButtons();
    updateFilterBadge();
  }

  function setLoading(isLoading) {
    state.loading = isLoading;
    els.findBtn.disabled = isLoading;
    els.surpriseBtn.disabled = isLoading;
    els.differentBtn.disabled = isLoading;
    els.retryBtn.disabled = isLoading;

    if (isLoading) {
      els.statusBox.classList.add("is-hidden");
      els.moreActions.classList.add("is-hidden");
      clearChildren(els.cardsGrid);
      renderSkeletons();
      els.skeletonGrid.classList.remove("is-hidden");
    } else {
      els.skeletonGrid.classList.add("is-hidden");
    }
  }

  function renderSkeletons() {
    if (els.skeletonGrid.childElementCount > 0) return;
    for (var i = 0; i < 3; i += 1) {
      var box = document.createElement("div");
      box.className = "skeleton-card";
      els.skeletonGrid.appendChild(box);
    }
  }

  function showStatus(message, options) {
    var opts = options || {};
    els.statusMessage.textContent = message;
    els.statusBox.classList.toggle("is-error", Boolean(opts.isError));
    els.retryBtn.classList.toggle("is-hidden", !opts.showRetry);
    els.statusBox.classList.remove("is-hidden");
  }

  function buildCardElement(card) {
    var article = document.createElement("article");
    article.className = "media-card";

    var posterWrap = document.createElement("div");
    posterWrap.className = "card-poster-wrap";
    if (typeof card.poster_url === "string" && card.poster_url.indexOf(TMDB_POSTER_ORIGIN) === 0) {
      var img = document.createElement("img");
      img.className = "card-poster";
      img.src = card.poster_url;
      img.alt = card.title || "";
      img.loading = "lazy";
      posterWrap.appendChild(img);
    } else {
      var ph = document.createElement("span");
      ph.className = "poster-placeholder";
      ph.textContent = t("noPoster");
      posterWrap.appendChild(ph);
    }

    var body = document.createElement("div");
    body.className = "card-body";

    var top = document.createElement("div");
    top.className = "card-top";
    var titleEl = document.createElement("h3");
    titleEl.className = "card-title";
    titleEl.textContent = card.title || "";
    var badge = document.createElement("span");
    badge.className = "card-badge";
    badge.textContent = card.media_type === "tv" ? t("badgeTv") : t("badgeMovie");
    top.appendChild(titleEl);
    top.appendChild(badge);

    var meta = document.createElement("div");
    meta.className = "card-meta";
    if (card.year !== null && card.year !== undefined) {
      var yearEl = document.createElement("span");
      yearEl.textContent = String(card.year);
      meta.appendChild(yearEl);
    }
    if (typeof card.rating === "number" && card.rating > 0) {
      var ratingEl = document.createElement("span");
      ratingEl.className = "card-rating";
      ratingEl.textContent = "\u2605 " + card.rating.toFixed(1);
      meta.appendChild(ratingEl);
    }

    var overview = document.createElement("p");
    overview.className = "card-overview";
    overview.textContent = card.overview ? card.overview : t("noOverview");

    body.appendChild(top);
    body.appendChild(meta);
    body.appendChild(overview);

    if (Array.isArray(card.genres) && card.genres.length > 0) {
      var genresEl = document.createElement("div");
      genresEl.className = "card-genres";
      genresEl.textContent = card.genres.join(" \u2022 ");
      body.appendChild(genresEl);
    }

    if (card.why) {
      var whyEl = document.createElement("p");
      whyEl.className = "card-why";
      whyEl.textContent = card.why;
      body.appendChild(whyEl);
    }

    var cardActions = document.createElement("div");
    cardActions.className = "card-actions";
    var saveBtn = document.createElement("button");
    saveBtn.type = "button";
    var saved = isSaved(card.media_type, card.id);
    saveBtn.className = "btn-save" + (saved ? " is-saved" : "");
    saveBtn.dataset.saveKey = card.media_type + ":" + String(card.id);
    saveBtn.setAttribute("aria-pressed", saved ? "true" : "false");
    saveBtn.textContent = saved ? t("savedActiveBtn") : t("saveBtn");
    saveBtn.addEventListener("click", function () {
      toggleSavedCard(card);
    });
    cardActions.appendChild(saveBtn);
    body.appendChild(cardActions);

    article.appendChild(posterWrap);
    article.appendChild(body);
    return article;
  }

  function renderCards(cards) {
    state.lastCards = Array.isArray(cards) ? cards : [];
    clearChildren(els.cardsGrid);
    if (state.lastCards.length === 0) {
      els.moreActions.classList.add("is-hidden");
      showStatus(t("noResults"), { isError: false, showRetry: false });
      return;
    }

    els.statusBox.classList.add("is-hidden");
    for (var i = 0; i < state.lastCards.length; i += 1) {
      els.cardsGrid.appendChild(buildCardElement(state.lastCards[i]));
    }
    recordSeen(state.lastCards);
    els.moreActions.classList.remove("is-hidden");
  }

  function buildFiltersPayload() {
    var filters = {
      era: state.filters.era,
      language: state.filters.language,
      excluded_genres: state.filters.excluded_genres.slice(),
    };
    if (state.filters.min_rating !== null) {
      filters.min_rating = state.filters.min_rating;
    }
    if (state.type !== "tv" && state.filters.time !== null) {
      filters.time = state.filters.time;
    }
    return filters;
  }

  async function runSearch(surpriseFlag) {
    if (state.loading) return;

    var endpoint = "/recommend";
    var payload = null;

    if (state.mode === "mood") {
      if (state.moods.length === 0) {
        showStatus(t("pickMoodFirst"), { isError: false, showRetry: false });
        return;
      }
      endpoint = surpriseFlag ? "/surprise" : "/recommend";
      payload = {
        type: state.type,
        moods: state.moods.slice(),
        filters: buildFiltersPayload(),
        seen: state.seen.slice(),
        ui_language: state.lang,
      };
    } else {
      if (!state.chosenTitle) {
        showStatus(t("pickTitleFirst"), { isError: false, showRetry: false });
        return;
      }
      endpoint = "/similar";
      payload = {
        source_id: state.chosenTitle.id,
        source_type: state.chosenTitle.media_type,
        type: state.type,
        filters: buildFiltersPayload(),
        seen: state.seen.slice(),
        surprise: Boolean(surpriseFlag),
        ui_language: state.lang,
      };
    }

    state.lastSurprise = Boolean(surpriseFlag);
    setLoading(true);
    try {
      var response = await window.fetch(endpoint, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });

      if (response.status === 429) {
        var retryAfter = parseInt(response.headers.get("Retry-After") || "60", 10);
        var waitSeconds = Number.isFinite(retryAfter) && retryAfter > 0 ? retryAfter : 60;
        showStatus(t("errorRateLimit").replace("{n}", String(waitSeconds)), {
          isError: true,
          showRetry: true,
        });
        return;
      }

      if (!response.ok) {
        showStatus(t("errorGeneric"), { isError: true, showRetry: true });
        return;
      }

      var data = await response.json();
      renderCards(Array.isArray(data.cards) ? data.cards : []);
    } catch (_err) {
      showStatus(t("errorGeneric"), { isError: true, showRetry: true });
    } finally {
      setLoading(false);
    }
  }

  function closeSuggestions() {
    state.suggestions = [];
    state.highlightIndex = -1;
    clearChildren(els.similarListbox);
    els.similarListbox.classList.add("is-hidden");
    els.similarInput.setAttribute("aria-expanded", "false");
    els.similarInput.setAttribute("aria-activedescendant", "");
  }

  function updateHighlight(nextIndex) {
    var items = els.similarListbox.querySelectorAll('[role="option"]');
    for (var i = 0; i < items.length; i += 1) {
      var active = i === nextIndex;
      items[i].classList.toggle("is-highlighted", active);
      items[i].setAttribute("aria-selected", active ? "true" : "false");
    }
    state.highlightIndex = nextIndex;
    if (nextIndex >= 0 && items[nextIndex]) {
      els.similarInput.setAttribute("aria-activedescendant", items[nextIndex].id);
    } else {
      els.similarInput.setAttribute("aria-activedescendant", "");
    }
  }

  function selectSuggestion(item) {
    state.chosenTitle = {
      id: item.id,
      media_type: item.media_type,
      title: item.title,
      year: item.year,
    };
    resetSeen();
    els.similarInput.value = "";
    els.similarHint.classList.add("is-hidden");
    closeSuggestions();
    renderChosenChip();
  }

  function renderSuggestions(items) {
    clearChildren(els.similarListbox);
    state.suggestions = items.slice(0, 8);
    state.highlightIndex = -1;

    if (state.suggestions.length === 0) {
      els.similarListbox.classList.add("is-hidden");
      els.similarInput.setAttribute("aria-expanded", "false");
      els.similarHint.textContent = t("similarNoMatch");
      els.similarHint.classList.remove("is-hidden");
      return;
    }

    els.similarHint.classList.add("is-hidden");
    for (var i = 0; i < state.suggestions.length; i += 1) {
      (function (item, idx) {
        var li = document.createElement("li");
        li.id = "similar-option-" + String(idx);
        li.className = "suggestion-item";
        li.setAttribute("role", "option");
        li.setAttribute("aria-selected", "false");

        if (typeof item.poster_url === "string" && item.poster_url.indexOf(TMDB_POSTER_ORIGIN) === 0) {
          var img = document.createElement("img");
          img.className = "suggestion-thumb";
          img.src = item.poster_url;
          img.alt = "";
          li.appendChild(img);
        } else {
          var ph = document.createElement("span");
          ph.className = "suggestion-thumb-ph";
          ph.textContent = "\uD83C\uDFAC";
          li.appendChild(ph);
        }

        var info = document.createElement("div");
        info.className = "suggestion-info";
        var titleEl = document.createElement("span");
        titleEl.className = "suggestion-title";
        titleEl.textContent = item.title || "";
        info.appendChild(titleEl);
        if (item.year) {
          var yearEl = document.createElement("span");
          yearEl.className = "suggestion-year";
          yearEl.textContent = String(item.year);
          info.appendChild(yearEl);
        }

        var badge = document.createElement("span");
        badge.className = "card-badge";
        badge.textContent = item.media_type === "tv" ? t("badgeTv") : t("badgeMovie");

        li.appendChild(info);
        li.appendChild(badge);
        li.addEventListener("click", function () {
          selectSuggestion(item);
        });
        els.similarListbox.appendChild(li);
      })(state.suggestions[i], i);
    }

    els.similarListbox.classList.remove("is-hidden");
    els.similarInput.setAttribute("aria-expanded", "true");
  }

  async function fetchSuggestions(queryText) {
    if (searchController) {
      searchController.abort();
    }
    searchController = new AbortController();

    try {
      var url = "/search?q=" + encodeURIComponent(queryText) + "&lang=" + encodeURIComponent(state.lang);
      var response = await window.fetch(url, { signal: searchController.signal });
      if (!response.ok) {
        if (response.status === 429) {
          var retryAfter = parseInt(response.headers.get("Retry-After") || "60", 10);
          var waitSeconds = Number.isFinite(retryAfter) && retryAfter > 0 ? retryAfter : 60;
          els.similarHint.textContent = t("errorRateLimit").replace("{n}", String(waitSeconds));
          els.similarHint.classList.remove("is-hidden");
        }
        closeSuggestions();
        return;
      }
      var data = await response.json();
      renderSuggestions(Array.isArray(data.suggestions) ? data.suggestions : []);
    } catch (err) {
      if (err && err.name === "AbortError") return;
      closeSuggestions();
    }
  }

  function wireEvents() {
    els.langToggle.addEventListener("click", function () {
      state.lang = state.lang === "ar" ? "en" : "ar";
      saveLang(state.lang);
      applyLanguage();
    });

    els.savedToggle.addEventListener("click", function () {
      state.savedOpen = !state.savedOpen;
      els.savedPanel.classList.toggle("is-hidden", !state.savedOpen);
      els.savedToggle.setAttribute("aria-expanded", state.savedOpen ? "true" : "false");
    });

    els.savedCloseBtn.addEventListener("click", function () {
      state.savedOpen = false;
      els.savedPanel.classList.add("is-hidden");
      els.savedToggle.setAttribute("aria-expanded", "false");
    });

    els.savedList.addEventListener("click", function (event) {
      var btn = event.target.closest("[data-remove-id]");
      if (!btn) return;
      removeSavedItem(btn.dataset.removeType, parseInt(btn.dataset.removeId, 10));
    });

    els.modeMood.addEventListener("click", function () {
      state.mode = "mood";
      resetSeen();
      updateModeUI();
    });

    els.modeSimilar.addEventListener("click", function () {
      state.mode = "similar";
      resetSeen();
      updateModeUI();
    });

    els.similarInput.addEventListener("input", function () {
      var q = els.similarInput.value.trim();
      if (searchTimer) {
        window.clearTimeout(searchTimer);
      }
      if (q.length < 2) {
        if (searchController) searchController.abort();
        els.similarHint.classList.add("is-hidden");
        closeSuggestions();
        return;
      }
      searchTimer = window.setTimeout(function () {
        fetchSuggestions(q);
      }, 300);
    });

    els.similarInput.addEventListener("keydown", function (event) {
      if (event.key === "Escape") {
        closeSuggestions();
        return;
      }
      if (state.suggestions.length === 0) {
        if (event.key === "Enter") {
          event.preventDefault();
        }
        return;
      }
      if (event.key === "ArrowDown") {
        event.preventDefault();
        var next = (state.highlightIndex + 1) % state.suggestions.length;
        updateHighlight(next);
      } else if (event.key === "ArrowUp") {
        event.preventDefault();
        var prev = state.highlightIndex <= 0 ? state.suggestions.length - 1 : state.highlightIndex - 1;
        updateHighlight(prev);
      } else if (event.key === "Enter") {
        event.preventDefault();
        if (state.highlightIndex >= 0 && state.suggestions[state.highlightIndex]) {
          selectSuggestion(state.suggestions[state.highlightIndex]);
        }
      }
    });

    els.clearChosenBtn.addEventListener("click", function () {
      state.chosenTitle = null;
      resetSeen();
      renderChosenChip();
      els.similarInput.focus();
    });

    els.typeGroup.addEventListener("click", function (event) {
      var btn = event.target.closest("[data-type]");
      if (!btn || btn.dataset.type === state.type) return;
      state.type = btn.dataset.type;
      resetSeen();
      updateTypeUI();
    });

    els.moodChips.addEventListener("click", function (event) {
      var btn = event.target.closest("[data-mood-id]");
      if (!btn || btn.disabled) return;
      var moodId = btn.dataset.moodId;
      var idx = state.moods.indexOf(moodId);
      if (idx !== -1) {
        state.moods.splice(idx, 1);
      } else if (state.moods.length < 3) {
        state.moods.push(moodId);
      }
      resetSeen();
      renderMoodChips();
    });

    els.timeOptions.addEventListener("click", function (event) {
      var btn = event.target.closest("[data-time]");
      if (!btn) return;
      state.filters.time = btn.dataset.time ? btn.dataset.time : null;
      resetSeen();
      syncChipGroup(els.timeOptions, "time", btn.dataset.time);
      updateFilterBadge();
    });

    els.ratingOptions.addEventListener("click", function (event) {
      var btn = event.target.closest("[data-rating]");
      if (!btn) return;
      state.filters.min_rating = btn.dataset.rating ? parseInt(btn.dataset.rating, 10) : null;
      resetSeen();
      syncChipGroup(els.ratingOptions, "rating", btn.dataset.rating);
      updateFilterBadge();
    });

    els.eraOptions.addEventListener("click", function (event) {
      var btn = event.target.closest("[data-era]");
      if (!btn) return;
      state.filters.era = btn.dataset.era;
      resetSeen();
      syncChipGroup(els.eraOptions, "era", btn.dataset.era);
      updateFilterBadge();
    });

    els.originLangSelect.addEventListener("change", function () {
      state.filters.language = els.originLangSelect.value;
      resetSeen();
      updateFilterBadge();
    });

    els.excludeGenres.addEventListener("click", function (event) {
      var btn = event.target.closest("[data-genre-id]");
      if (!btn) return;
      var genreId = parseInt(btn.dataset.genreId, 10);
      var idx = state.filters.excluded_genres.indexOf(genreId);
      if (idx !== -1) {
        state.filters.excluded_genres.splice(idx, 1);
      } else {
        state.filters.excluded_genres.push(genreId);
      }
      resetSeen();
      renderExcludeGenres();
      updateFilterBadge();
    });

    els.findBtn.addEventListener("click", function () {
      runSearch(false);
    });

    els.surpriseBtn.addEventListener("click", function () {
      runSearch(true);
    });

    els.differentBtn.addEventListener("click", function () {
      runSearch(false);
    });

    els.retryBtn.addEventListener("click", function () {
      runSearch(state.lastSurprise);
    });
  }

  applyLanguage();
  updateTypeUI();
  updateModeUI();
  wireEvents();
})();
