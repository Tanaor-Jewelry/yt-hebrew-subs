// Minimal imitation of YouTube's SPA behaviour (no innerHTML: page runs under Trusted Types CSP).
(function () {
  const video = document.querySelector('video');
  const player = document.getElementById('movie_player');
  const VIDEOS = { AAAAAAAAAAA: 'videoA', BBBBBBBBBBB: 'videoC', CCCCCCCCCCC: 'videoC' };

  function idFromUrl() { return new URL(location.href).searchParams.get('v'); }
  function load(id) { video.src = '/__fake__/' + (VIDEOS[id] || 'videoA') + '.webm'; video.load(); }

  // like YouTube: tapping the player toggles play/pause
  window.__playerClicks = 0;
  player.addEventListener('click', function () {
    window.__playerClicks++;
    if (video.paused) video.play(); else video.pause();
  });

  window.__nav = function (id) {
    history.pushState({}, '', '/watch?v=' + id);
    load(id);
    window.dispatchEvent(new Event('yt-navigate-finish'));
  };

  document.getElementById('fs').addEventListener('click', function () {
    document.getElementById('player-container-id').requestFullscreen();
  });

  load(idFromUrl());
})();
