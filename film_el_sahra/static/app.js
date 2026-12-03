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
    actorSuggestions: [],
    highlightIndex: -1,
    actorHighlightIndex: -1,
    filters: {
      time: null,
      min_rating: null,
      exclude_18_plus: false,
      era: "any",
      language: "any",
      included_genres: [],
      actor_id: null,
      actor_name: null,
    },
    seen: [],
    seenBeforeLastCards: [],
    saved: loadSaved(),
    savedOpen: false,
    loading: false,
    refreshAfterLoad: false,
    lastSurprise: false,
    lastCards: [],
  };

  var searchTimer = null;
  var searchController = null;
  var actorSearchTimer = null;
  var actorSearchController = null;

  var els = {
    metaDesc: document.getElementById("meta-description"),
    langToggle: document.getElementById("lang-toggle"),
    savedToggle: document.getElementById("saved-toggle"),
    appTitle: document.getElementById("app-title"),
    appTagline: document.getElementById("app-tagline"),
    heroKicker: document.getElementById("hero-kicker"),
    heroTitle: document.getElementById("hero-title"),
    heroCopy: document.getElementById("hero-copy"),
    modeKicker: document.getElementById("mode-kicker"),
    moodSubtitle: document.getElementById("mood-subtitle"),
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
    actorLabel: document.getElementById("actor-label"),
    actorInput: document.getElementById("actor-input"),
    actorListbox: document.getElementById("actor-listbox"),
    actorHint: document.getElementById("actor-hint"),
    chosenActorChip: document.getElementById("chosen-actor-chip"),
    chosenActorLabel: document.getElementById("chosen-actor-label"),
    clearActorBtn: document.getElementById("clear-actor-btn"),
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
    age18Label: document.getElementById("age-18-label"),
    age18Toggle: document.getElementById("age-18-toggle"),
    age18Note: document.getElementById("age-18-note"),
    eraLabel: document.getElementById("era-label"),
    eraOptions: document.getElementById("era-options"),
    langLabel: document.getElementById("lang-label"),
    originLangSelect: document.getElementById("origin-lang-select"),
    includeLabel: document.getElementById("include-label"),
    includeGenres: document.getElementById("include-genres"),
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
    tmdbLogo: document.getElementById("tmdb-logo"),
    tmdbLogoFallback: document.getElementById("tmdb-logo-fallback"),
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
      titleEl.dir = "auto";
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

  function renderIncludeGenres() {
    clearChildren(els.includeGenres);
    for (var i = 0; i < I18N.includeGenres.length; i += 1) {
      var genre = I18N.includeGenres[i];
      var selected = state.filters.included_genres.indexOf(genre.id) !== -1;
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "chip" + (selected ? " is-active" : "");
      btn.dataset.genreId = String(genre.id);
      btn.setAttribute("aria-pressed", selected ? "true" : "false");
      btn.textContent = genre[state.lang];
      els.includeGenres.appendChild(btn);
    }
  }

  function updateFilterBadge() {
    var count = 0;
    if (state.type !== "tv" && state.filters.actor_id === null && state.filters.time !== null) count += 1;
    if (state.filters.min_rating !== null) count += 1;
    if (state.filters.exclude_18_plus) count += 1;
    if (state.filters.era !== "any") count += 1;
    if (state.filters.language !== "any") count += 1;
    if (state.filters.included_genres.length > 0) count += 1;
    if (state.filters.actor_id !== null) count += 1;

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
    } else {
      els.timeFilterGroup.classList.remove("is-hidden");
      var actorSelected = state.filters.actor_id !== null;
      els.timeOptions.classList.toggle("is-hidden", actorSelected);
      els.timeBothNote.classList.toggle("is-hidden", !actorSelected && state.type !== "both");
      els.timeBothNote.textContent = actorSelected ? t("actorTimeNote") : t("timeBothNote");
    }
    updateFilterBadge();
  }

  function updateModeUI() {
    var isMood = state.mode === "mood";
    var isSimilar = state.mode === "similar";
    els.modeMood.classList.toggle("is-active", isMood);
    els.modeMood.setAttribute("aria-selected", isMood ? "true" : "false");
    els.modeSimilar.classList.toggle("is-active", isSimilar);
    els.modeSimilar.setAttribute("aria-selected", isSimilar ? "true" : "false");

    els.moodPanel.classList.toggle("is-hidden", !isMood);
    els.similarPanel.classList.toggle("is-hidden", !isSimilar);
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
    els.chosenLabel.dir = "auto";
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
    els.heroKicker.textContent = t("heroKicker");
    els.heroTitle.textContent = t("heroTitle");
    els.heroCopy.textContent = t("heroCopy");
    els.modeKicker.textContent = t("modeKicker");
    els.moodSubtitle.textContent = t("moodSubtitle");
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
    els.actorLabel.textContent = t("actorLabel");
    els.actorInput.placeholder = t("actorInputPlaceholder");
    els.clearActorBtn.setAttribute("aria-label", t("clearActor"));
    els.filtersLabel.textContent = t("filtersLabel");
    els.timeLabel.textContent = t("timeLabel");
    els.timeBothNote.textContent = t("timeBothNote");

    var timeMap = { "": "timeAny", short: "timeShort", medium: "timeMedium", long: "timeLong" };
    var timeBtns = els.timeOptions.querySelectorAll("[data-time]");
    for (var j = 0; j < timeBtns.length; j += 1) {
      timeBtns[j].textContent = t(timeMap[timeBtns[j].dataset.time]);
    }

    els.ratingLabel.textContent = t("ratingLabel");
    els.age18Label.textContent = t("age18Label");
    els.age18Toggle.textContent = t("age18Toggle");
    els.age18Note.textContent = t("age18Note");
    els.age18Toggle.classList.toggle("is-active", state.filters.exclude_18_plus);
    els.age18Toggle.setAttribute("aria-pressed", state.filters.exclude_18_plus ? "true" : "false");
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

    els.includeLabel.textContent = t("includeLabel");
    els.findBtn.textContent = t("findBtn");
    els.surpriseBtn.textContent = t("surpriseBtn");
    els.differentBtn.textContent = t("differentBtn");
    els.retryBtn.textContent = t("retryBtn");
    els.savedHeading.textContent = t("savedHeading");
    els.savedCloseBtn.textContent = t("savedClose");
    els.savedEmpty.textContent = t("savedEmpty");
    els.privacyLine.textContent = t("privacyLine");

    renderMoodChips();
    renderIncludeGenres();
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

  function imdbUrlForCard(card) {
    if (typeof card.imdb_id === "string" && /^tt[0-9]{7,12}$/.test(card.imdb_id)) {
      return "https://www.imdb.com/title/" + card.imdb_id + "/";
    }
    var query = (card.title || "") + (card.year ? " " + String(card.year) : "");
    return "https://www.imdb.com/find/?q=" + encodeURIComponent(query.trim());
  }

  function buildCardElement(card) {
    var article = document.createElement("article");
    article.className = "media-card";
    var imdbUrl = imdbUrlForCard(card);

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
    var posterLink = document.createElement("a");
    posterLink.className = "card-poster-link";
    posterLink.href = imdbUrl;
    posterLink.target = "_blank";
    posterLink.rel = "noopener noreferrer";
    posterLink.setAttribute("aria-label", "IMDb: " + (card.title || ""));
    posterLink.appendChild(posterWrap);

    var body = document.createElement("div");
    body.className = "card-body";

    var top = document.createElement("div");
    top.className = "card-top";
    var titleEl = document.createElement("h3");
    titleEl.className = "card-title";
    titleEl.dir = "auto";
    titleEl.textContent = card.title || "";
    var titleLink = document.createElement("a");
    titleLink.className = "card-title-link";
    titleLink.href = imdbUrl;
    titleLink.target = "_blank";
    titleLink.rel = "noopener noreferrer";
    titleLink.appendChild(titleEl);
    var badge = document.createElement("span");
    badge.className = "card-badge";
    badge.textContent = card.media_type === "tv" ? t("badgeTv") : t("badgeMovie");
    top.appendChild(titleLink);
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
    overview.dir = "auto";
    overview.textContent = card.overview ? card.overview : t("noOverview");

    body.appendChild(top);
    body.appendChild(meta);
    body.appendChild(overview);

    if (Array.isArray(card.genres) && card.genres.length > 0) {
      var genresEl = document.createElement("div");
      genresEl.className = "card-genres";
      genresEl.dir = "auto";
      genresEl.textContent = card.genres.join(" \u2022 ");
      body.appendChild(genresEl);
    }

    if (card.why) {
      var whyEl = document.createElement("p");
      whyEl.className = "card-why";
      whyEl.dir = "auto";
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

    article.appendChild(posterLink);
    article.appendChild(body);
    return article;
  }

  function renderCards(cards) {
    state.lastCards = Array.isArray(cards) ? cards : [];
    state.seenBeforeLastCards = state.seen.slice();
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
      included_genres: state.filters.included_genres.slice(),
      exclude_18_plus: state.filters.exclude_18_plus,
    };
    if (state.filters.min_rating !== null) {
      filters.min_rating = state.filters.min_rating;
    }
    if (state.type !== "tv" && state.filters.actor_id === null && state.filters.time !== null) {
      filters.time = state.filters.time;
    }
    if (state.filters.actor_id !== null) {
      filters.actor_id = state.filters.actor_id;
      filters.actor_name = state.filters.actor_name;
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
      if (state.refreshAfterLoad) {
        state.refreshAfterLoad = false;
        state.seen = state.seenBeforeLastCards.slice();
        runSearch(state.lastSurprise);
      }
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
      poster_url: item.poster_url,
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
        titleEl.dir = "auto";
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

  async function refreshChosenTitle(language) {
    if (!state.chosenTitle) return;
    var selectedId = state.chosenTitle.id;
    var selectedType = state.chosenTitle.media_type;
    var queryText = state.chosenTitle.title;
    try {
      var url = "/search?q=" + encodeURIComponent(queryText) + "&lang=" + encodeURIComponent(language);
      var response = await window.fetch(url);
      if (!response.ok || state.lang !== language) return;
      var data = await response.json();
      var suggestions = Array.isArray(data.suggestions) ? data.suggestions : [];
      var match = suggestions.find(function (item) {
        return item.id === selectedId && item.media_type === selectedType;
      });
      if (!match || !state.chosenTitle || state.chosenTitle.id !== selectedId) return;
      state.chosenTitle.title = match.title;
      state.chosenTitle.year = match.year;
      state.chosenTitle.poster_url = match.poster_url;
      renderChosenChip();
    } catch (_err) {
      // Keep the selected title usable if localization search is unavailable.
    }
  }

  function closeActorSuggestions() {
    state.actorSuggestions = [];
    state.actorHighlightIndex = -1;
    clearChildren(els.actorListbox);
    els.actorListbox.classList.add("is-hidden");
    els.actorInput.setAttribute("aria-expanded", "false");
    els.actorInput.setAttribute("aria-activedescendant", "");
  }

  function updateActorHighlight(nextIndex) {
    var items = els.actorListbox.querySelectorAll('[role="option"]');
    for (var i = 0; i < items.length; i += 1) {
      var active = i === nextIndex;
      items[i].classList.toggle("is-highlighted", active);
      items[i].setAttribute("aria-selected", active ? "true" : "false");
    }
    state.actorHighlightIndex = nextIndex;
    els.actorInput.setAttribute(
      "aria-activedescendant",
      nextIndex >= 0 && items[nextIndex] ? items[nextIndex].id : ""
    );
  }

  function selectActor(person) {
    state.filters.actor_id = person.id;
    state.filters.actor_name = person.name;
    resetSeen();
    els.actorInput.value = "";
    els.chosenActorLabel.textContent = person.name;
    els.chosenActorChip.classList.remove("is-hidden");
    els.actorHint.classList.add("is-hidden");
    closeActorSuggestions();
    updateTypeUI();
  }

  function renderActorSuggestions(people) {
    clearChildren(els.actorListbox);
    state.actorSuggestions = people.slice(0, 8);
    state.actorHighlightIndex = -1;
    if (state.actorSuggestions.length === 0) {
      els.actorListbox.classList.add("is-hidden");
      els.actorInput.setAttribute("aria-expanded", "false");
      els.actorHint.textContent = t("actorNoMatch");
      els.actorHint.classList.remove("is-hidden");
      return;
    }

    els.actorHint.classList.add("is-hidden");
    for (var i = 0; i < state.actorSuggestions.length; i += 1) {
      (function (person, idx) {
        var li = document.createElement("li");
        li.id = "actor-option-" + String(idx);
        li.className = "suggestion-item";
        li.setAttribute("role", "option");
        li.setAttribute("aria-selected", "false");
        if (typeof person.profile_url === "string" && person.profile_url.indexOf(TMDB_POSTER_ORIGIN) === 0) {
          var img = document.createElement("img");
          img.className = "suggestion-thumb actor-thumb";
          img.src = person.profile_url;
          img.alt = "";
          li.appendChild(img);
        } else {
          var placeholder = document.createElement("span");
          placeholder.className = "suggestion-thumb-ph";
          placeholder.textContent = "★";
          li.appendChild(placeholder);
        }
        var info = document.createElement("div");
        info.className = "suggestion-info";
        var name = document.createElement("span");
        name.className = "suggestion-title";
        name.dir = "auto";
        name.textContent = person.name || "";
        info.appendChild(name);
        li.appendChild(info);
        li.addEventListener("click", function () { selectActor(person); });
        els.actorListbox.appendChild(li);
      })(state.actorSuggestions[i], i);
    }
    els.actorListbox.classList.remove("is-hidden");
    els.actorInput.setAttribute("aria-expanded", "true");
  }

  async function fetchActorSuggestions(queryText) {
    if (actorSearchController) actorSearchController.abort();
    actorSearchController = new AbortController();
    try {
      var url = "/search/actors?q=" + encodeURIComponent(queryText) + "&lang=" + encodeURIComponent(state.lang);
      var response = await window.fetch(url, { signal: actorSearchController.signal });
      if (!response.ok) {
        closeActorSuggestions();
        if (response.status === 429) {
          els.actorHint.textContent = t("errorRateLimit").replace("{n}", response.headers.get("Retry-After") || "60");
          els.actorHint.classList.remove("is-hidden");
        }
        return;
      }
      var data = await response.json();
      renderActorSuggestions(Array.isArray(data.actors) ? data.actors : []);
    } catch (err) {
      if (!err || err.name !== "AbortError") closeActorSuggestions();
    }
  }

  function wireEvents() {
    els.langToggle.addEventListener("click", function () {
      state.lang = state.lang === "ar" ? "en" : "ar";
      saveLang(state.lang);
      applyLanguage();
      updateTypeUI();
      var similarQuery = els.similarInput.value.trim();
      var actorQuery = els.actorInput.value.trim();
      if (similarQuery.length >= 2) fetchSuggestions(similarQuery);
      if (actorQuery.length >= 2) fetchActorSuggestions(actorQuery);
      if (state.chosenTitle) refreshChosenTitle(state.lang);
      if (state.loading) {
        state.refreshAfterLoad = true;
      } else if (state.lastCards.length > 0) {
        state.seen = state.seenBeforeLastCards.slice();
        runSearch(state.lastSurprise);
      }
    });

    els.savedToggle.addEventListener("click", function () {
      state.savedOpen = !state.savedOpen;
      els.savedPanel.classList.toggle("is-hidden", !state.savedOpen);
      els.savedToggle.setAttribute("aria-expanded", state.savedOpen ? "true" : "false");
      if (state.savedOpen) {
        renderSavedList();
        els.savedPanel.scrollIntoView({ behavior: "smooth", block: "start" });
      }
    });

    els.savedCloseBtn.addEventListener("click", function () {
      state.savedOpen = false;
      els.savedPanel.classList.add("is-hidden");
      els.savedToggle.setAttribute("aria-expanded", "false");
      els.savedToggle.focus();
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

    els.similarInput.addEventListener("focus", function () {
      window.requestAnimationFrame(function () {
        if (els.similarPanel.getBoundingClientRect().top < 16) {
          els.similarPanel.scrollIntoView({ behavior: "smooth", block: "start" });
        }
      });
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

    els.actorInput.addEventListener("input", function () {
      var q = els.actorInput.value.trim();
      state.filters.actor_id = null;
      state.filters.actor_name = null;
      els.chosenActorChip.classList.add("is-hidden");
      resetSeen();
      updateTypeUI();
      if (actorSearchTimer) window.clearTimeout(actorSearchTimer);
      if (q.length < 2) {
        if (actorSearchController) actorSearchController.abort();
        els.actorHint.classList.add("is-hidden");
        closeActorSuggestions();
        return;
      }
      actorSearchTimer = window.setTimeout(function () { fetchActorSuggestions(q); }, 300);
    });

    els.actorInput.addEventListener("keydown", function (event) {
      if (event.key === "Escape") { closeActorSuggestions(); return; }
      if (state.actorSuggestions.length === 0) {
        if (event.key === "Enter") event.preventDefault();
        return;
      }
      if (event.key === "ArrowDown") {
        event.preventDefault();
        updateActorHighlight((state.actorHighlightIndex + 1) % state.actorSuggestions.length);
      } else if (event.key === "ArrowUp") {
        event.preventDefault();
        updateActorHighlight(state.actorHighlightIndex <= 0 ? state.actorSuggestions.length - 1 : state.actorHighlightIndex - 1);
      } else if (event.key === "Enter") {
        event.preventDefault();
        if (state.actorSuggestions[state.actorHighlightIndex]) selectActor(state.actorSuggestions[state.actorHighlightIndex]);
      }
    });

    els.clearActorBtn.addEventListener("click", function () {
      state.filters.actor_id = null;
      state.filters.actor_name = null;
      resetSeen();
      els.chosenActorChip.classList.add("is-hidden");
      updateTypeUI();
      els.actorInput.focus();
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

    els.age18Toggle.addEventListener("click", function () {
      state.filters.exclude_18_plus = !state.filters.exclude_18_plus;
      resetSeen();
      els.age18Toggle.classList.toggle("is-active", state.filters.exclude_18_plus);
      els.age18Toggle.setAttribute("aria-pressed", state.filters.exclude_18_plus ? "true" : "false");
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

    els.includeGenres.addEventListener("click", function (event) {
      var btn = event.target.closest("[data-genre-id]");
      if (!btn) return;
      var genreId = parseInt(btn.dataset.genreId, 10);
      var idx = state.filters.included_genres.indexOf(genreId);
      if (idx !== -1) {
        state.filters.included_genres.splice(idx, 1);
      } else {
        state.filters.included_genres.push(genreId);
      }
      resetSeen();
      renderIncludeGenres();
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

  els.tmdbLogo.addEventListener("load", function () {
    els.tmdbLogoFallback.classList.add("is-hidden");
    els.tmdbLogo.classList.remove("is-hidden");
  });
  if (els.tmdbLogo.complete && els.tmdbLogo.naturalWidth > 0) {
    els.tmdbLogoFallback.classList.add("is-hidden");
    els.tmdbLogo.classList.remove("is-hidden");
  }

  applyLanguage();
  updateTypeUI();
  updateModeUI();
  wireEvents();
})();
