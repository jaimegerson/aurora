// Aurora — JS mínimo (sem dependências)
(function () {
  // PWA
  if ('serviceWorker' in navigator) navigator.serviceWorker.register('/sw.js').catch(function () {});

  // Chat: polling leve (substituível por WebSocket/Reverb sem mudar as vistas)
  var box = document.getElementById('msgs');
  if (box) {
    var url = box.dataset.poll, last = parseInt(box.dataset.last || '0', 10), timer;
    var scroll = function () { box.scrollTop = box.scrollHeight; };
    scroll();
    var esc = function (s) { var d = document.createElement('div'); d.textContent = s; return d.innerHTML; };
    var tick = function () {
      if (document.hidden) return;
      fetch(url + '?after=' + last, { headers: { 'Accept': 'application/json' }, credentials: 'same-origin' })
        .then(function (r) { return r.ok ? r.json() : null; })
        .then(function (j) {
          if (!j) return;
          if (j.messages.length) {
            j.messages.forEach(function (m) {
              last = Math.max(last, m.id);
              var cls = m.system ? 'sys' : (m.mine ? 'me' : '');
              box.insertAdjacentHTML('beforeend', '<div class="bubble ' + cls + '">' + esc(m.body) + (m.system ? '' : '<time>' + m.time + '</time>') + '</div>');
            });
            scroll();
            if (j.messages.some(function (m) { return m.system; })) location.reload(); // estado da reserva/conversa mudou
          }
        }).catch(function () {});
    };
    timer = setInterval(tick, 4000);
    var form = document.getElementById('composer');
    if (form) {
      var ta = form.querySelector('textarea');
      form.addEventListener('submit', function (e) {
        e.preventDefault();
        var body = ta.value.trim(); if (!body) return;
        var btn = form.querySelector('button'); btn.disabled = true;
        fetch(form.action, { method: 'POST', credentials: 'same-origin',
          headers: { 'Accept': 'application/json', 'X-CSRFToken': form.querySelector('[name=csrfmiddlewaretoken]').value, 'Content-Type': 'application/json' },
          body: JSON.stringify({ body: body }) })
          .then(function (r) { if (r.status === 422) { alert('Esta mensagem não pode ser enviada.'); } else { ta.value = ''; tick(); } })
          .catch(function () { alert('Sem ligação. Tente novamente.'); })
          .finally(function () { btn.disabled = false; ta.focus(); });
      });
      ta.addEventListener('keydown', function (e) { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); form.requestSubmit(); } });
    }
  }

  // Filtro por distância: usar a localização do utilizador (só guest houses)
  var geo = document.getElementById('geo-btn');
  if (geo && navigator.geolocation) {
    geo.addEventListener('click', function () {
      navigator.geolocation.getCurrentPosition(function (p) {
        document.getElementById('near').value = p.coords.latitude.toFixed(5) + ',' + p.coords.longitude.toFixed(5);
        geo.textContent = 'Localização definida ✓';
      }, function () { alert('Não foi possível obter a localização.'); });
    });
  } else if (geo) { geo.style.display = 'none'; }

  // Zonas dependentes da cidade
  document.querySelectorAll('select[data-zones]').forEach(function (city) {
    var zone = document.getElementById(city.dataset.zones);
    var all = Array.prototype.slice.call(zone.options).map(function (o) { return { v: o.value, t: o.text, c: o.dataset.city }; });
    var sel = zone.dataset.selected;
    var render = function () {
      zone.innerHTML = '';
      all.forEach(function (o) {
        if (!o.v || !city.value || o.c === city.value) { var op = new Option(o.t, o.v, false, o.v === sel); op.dataset.city = o.c; zone.add(op); }
      });
    };
    city.addEventListener('change', function () { sel = ''; render(); });
    render();
  });

  // Confirmações
  document.querySelectorAll('[data-confirm]').forEach(function (el) {
    el.addEventListener('submit', function (e) { if (!confirm(el.dataset.confirm)) e.preventDefault(); });
  });
})();
