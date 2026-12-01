(function () {
  "use strict";

  var I18N = window.FILM_I18N;
  var LANG_STORAGE_KEY = "film_el_sahra_lang";
  var SEEN_MAX = 300;
  var TMDB_POSTER_PREFIX = "https://image.tmdb.org/";

  var state = {
    lang: loadLang(),
    mode: "mood",
    type: "movie",
    moods: [],
    filters: {
      time: null,
      min_rating: null,
      era: "any",
      language: "any",
      excluded_genres: [],
    },
    seen: [],
    loading: false,
    lastEndpoint: "/recommend",
    hasResults: false,
  };

  var els = {
    langToggle: document.getElementById("lang-toggle"),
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
    similarPlaceholder: document.getElementById("similar-placeholder"),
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
    els.filtersPanel.classList.toggle("is-hidden", !isMood);
    els.actionsPanel.classList.toggle("is-hidden", !isMood);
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

  function applyLanguage() {
    document.documentElement.lang = state.lang;
    document.documentElement.dir = state.lang === "ar" ? "rtl" : "ltr";
    document.title = t("pageTitle");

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
    els.similarPlaceholder.textContent = t("similarPlaceholder");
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

    renderMoodChips();
    renderExcludeGenres();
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
    if (typeof card.poster_url === "string" && card.poster_url.indexOf(TMDB_POSTER_PREFIX) === 0) {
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

    article.appendChild(posterWrap);
    article.appendChild(body);
    return article;
  }

  function renderCards(cards) {
    clearChildren(els.cardsGrid);
    if (!cards || cards.length === 0) {
      state.hasResults = false;
      els.moreActions.classList.add("is-hidden");
      showStatus(t("noResults"), { isError: false, showRetry: false });
      return;
    }

    els.statusBox.classList.add("is-hidden");
    for (var i = 0; i < cards.length; i += 1) {
      els.cardsGrid.appendChild(buildCardElement(cards[i]));
    }
    recordSeen(cards);
    state.hasResults = true;
    els.moreActions.classList.remove("is-hidden");
  }

  function buildRecommendPayload() {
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
    return {
      type: state.type,
      moods: state.moods.slice(),
      filters: filters,
      seen: state.seen.slice(),
      ui_language: state.lang,
    };
  }

  async function fetchRecommendations(endpoint) {
    if (state.loading) return;
    if (state.moods.length === 0) {
      showStatus(t("pickMoodFirst"), { isError: false, showRetry: false });
      return;
    }

    state.lastEndpoint = endpoint;
    setLoading(true);
    try {
      var response = await window.fetch(endpoint, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(buildRecommendPayload()),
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

  function wireEvents() {
    els.langToggle.addEventListener("click", function () {
      state.lang = state.lang === "ar" ? "en" : "ar";
      saveLang(state.lang);
      applyLanguage();
    });

    els.modeMood.addEventListener("click", function () {
      state.mode = "mood";
      updateModeUI();
    });

    els.modeSimilar.addEventListener("click", function () {
      state.mode = "similar";
      updateModeUI();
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
      fetchRecommendations("/recommend");
    });

    els.surpriseBtn.addEventListener("click", function () {
      fetchRecommendations("/surprise");
    });

    els.differentBtn.addEventListener("click", function () {
      fetchRecommendations("/recommend");
    });

    els.retryBtn.addEventListener("click", function () {
      fetchRecommendations(state.lastEndpoint);
    });
  }

  applyLanguage();
  updateTypeUI();
  updateModeUI();
  wireEvents();
})();
