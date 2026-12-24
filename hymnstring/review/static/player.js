(function () {
  "use strict";
  var session = JSON.parse(document.getElementById("session").textContent);
  var audio = document.getElementById("player");
  var timeline = session.timeline;
  var overFile = location.protocol === "file:";
  audio.src = overFile ? session.audio_file_url || "" : "/audio";

  // Index of the last window starting at or before t whose end is after t, or -1.
  function find(windows, t) {
    var lo = 0, hi = windows.length - 1, hit = -1;
    while (lo <= hi) {
      var mid = (lo + hi) >> 1;
      if (windows[mid].start_s <= t) { hit = mid; lo = mid + 1; } else { hi = mid - 1; }
    }
    return hit >= 0 && t < windows[hit].end_s ? hit : -1;
  }

  var litSyllable = null, litPhrase = null;
  function setNow(nodes, on) {
    for (var i = 0; i < nodes.length; i++) nodes[i].classList.toggle("now", on);
  }
  function update() {
    var t = audio.currentTime;
    var s = find(timeline.syllables, t);
    var syllable = s < 0 ? null : timeline.syllables[s].index;
    var p = find(timeline.phrases, t);
    var phrase = p < 0 ? null : timeline.phrases[p].phrase_id;
    if (syllable !== litSyllable) {
      if (litSyllable !== null) setNow(document.querySelectorAll('[data-syllable="' + litSyllable + '"]'), false);
      if (syllable !== null) setNow(document.querySelectorAll('[data-syllable="' + syllable + '"]'), true);
      litSyllable = syllable;
    }
    if (phrase !== litPhrase) {
      var figures = document.querySelectorAll("figure[data-phrase]");
      for (var i = 0; i < figures.length; i++) {
        figures[i].classList.toggle("now", phrase !== null && figures[i].getAttribute("data-phrase") === phrase);
      }
      litPhrase = phrase;
    }
  }
  function frame() {
    update();
    if (!audio.paused && !audio.ended) requestAnimationFrame(frame);
  }
  audio.addEventListener("timeupdate", update);
  audio.addEventListener("seeked", update);
  audio.addEventListener("play", function () { requestAnimationFrame(frame); });

  // A click on a lyric seeks to the start of its syllable.
  var lyrics = document.querySelectorAll(".lyric[data-syllable]");
  Array.prototype.forEach.call(lyrics, function (lyric) {
    lyric.addEventListener("click", function () {
      var n = Number(lyric.getAttribute("data-syllable"));
      for (var i = 0; i < timeline.syllables.length; i++) {
        if (timeline.syllables[i].index === n) { audio.currentTime = timeline.syllables[i].start_s; update(); return; }
      }
    });
  });

  // The fix form.
  var NAME_KEY = "hymnstring.reviewer";
  Array.prototype.forEach.call(document.querySelectorAll("figure[data-phrase]"), function (figure) {
    var id = figure.getAttribute("data-phrase");
    var info = session.phrases[id] || {};
    var button = figure.querySelector(".fixbutton");
    var form = figure.querySelector(".fixform");
    if (!button || !form) return;
    var after = form.querySelector(".after");
    var comment = form.querySelector(".comment");
    var reviewer = form.querySelector(".reviewer");
    var save = form.querySelector(".save");
    var msg = form.querySelector(".msg");
    after.value = info.notation || "";
    try { reviewer.value = localStorage.getItem(NAME_KEY) || ""; } catch (e) { /* storage blocked */ }
    if (overFile) {
      save.disabled = true;
      form.querySelector(".hint").textContent = "open this page through the review server to save";
    }
    button.addEventListener("click", function () { form.classList.toggle("open"); });
    var approve = figure.querySelector(".approve");
    if (approve) {
      var approvemsg = figure.querySelector(".approvemsg");
      approve.addEventListener("click", function () {
        approvemsg.textContent = "";
        if (!reviewer.value.trim()) { approvemsg.textContent = "enter your name first (in the Fix form)"; form.classList.add("open"); return; }
        try { localStorage.setItem(NAME_KEY, reviewer.value); } catch (e) { /* storage blocked */ }
        fetch("/approve", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ phrase_id: id, reviewer: reviewer.value })
        }).then(function (response) {
          if (response.status === 200) { approvemsg.textContent = "marked as right"; return; }
          return response.json().then(function (body) { approvemsg.textContent = body.error || "refused"; },
            function () { approvemsg.textContent = "refused (status " + response.status + ")"; });
        }, function () { approvemsg.textContent = "could not reach the review server"; });
      });
      if (overFile) approve.disabled = true;
    }
    save.addEventListener("click", function () {
      msg.textContent = "";
      try { localStorage.setItem(NAME_KEY, reviewer.value); } catch (e) { /* storage blocked */ }
      fetch("/fix", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ phrase_id: id, after: after.value, comment: comment.value, reviewer: reviewer.value })
      }).then(function (response) {
        if (response.status === 200) { location.reload(); return; }
        return response.json().then(function (body) { msg.textContent = body.error || "the fix was refused"; },
          function () { msg.textContent = "the fix was refused (status " + response.status + ")"; });
      }, function () { msg.textContent = "could not reach the review server"; });
    });
  });
})();
