/* Óptica Matiz Visión — return.js */
(function () {
  'use strict';
  var MV = window.MV;
  if (!MV || !MV.api) { console.error('return.js: MV.api no disponible.'); return; }
  var api = MV.api, esc = MV.escape || function (s) { return s; };
  var container = document.getElementById('return-container');
  var dataEl = document.getElementById('return-data');
  var token = dataEl ? (dataEl.getAttribute('data-token') || '') : '';
  var tbkToken = dataEl ? (dataEl.getAttribute('data-tbk-token') || '') : '';
  var tipoInit = dataEl ? (dataEl.getAttribute('data-tipo') || 'orden') : 'orden';

  function paint(kind, title, msg, links, extraHtml) {
    var icon = kind === 'success'
      ? '<i class="bi bi-check-circle-fill"></i>'
      : (kind === 'error' ? '<i class="bi bi-x-circle-fill"></i>' : '<i class="bi bi-exclamation-triangle-fill"></i>');
    var cls = kind === 'success' ? 'success' : 'error';
    var btns = (links || []).map(function (l) {
      return '<a class="btn ' + (l.primary ? 'btn-cta' : 'btn-outline-mv') + ' mx-1" href="' + l.href + '">' + esc(l.text) + '</a>';
    }).join('');
    container.innerHTML =
      '<div class="mv-result ' + cls + '">' +
        '<div class="icon">' + icon + '</div>' +
        '<h1>' + esc(title) + '</h1>' +
        '<p class="text-secondary">' + esc(msg) + '</p>' +
        (extraHtml || '') +
        '<div class="mt-3">' + btns + '</div>' +
      '</div>';
  }

  if (!token && !tbkToken) {
    var backHref = tipoInit === 'cita' ? '/citas/' : '/catalogo/';
    var backTxt = tipoInit === 'cita' ? 'Volver a agendar cita' : 'Volver al catálogo';
    paint('error', 'Pago anulado', 'No se recibió el token de la transacción. Es probable que el pago se haya anulado o cerrado la ventana.', [
      { href: backHref, text: backTxt, primary: true }
    ]);
    return;
  }

  var bodyPayload = token ? { token_ws: token } : { tbk_token: tbkToken };

  // Confirmar o anular el pago en el backend (idempotente)
  api.post('/payments/webpay/return/', { body: bodyPayload }).then(function (r) {
    var st = (r.data && r.data.status) ? String(r.data.status) : '';
    var tipo = (r.data && r.data.tipo) ? String(r.data.tipo) : tipoInit;

    if (tipo === 'cita') {
      if (r.ok && st === 'AUTHORIZED') {
        var c = (r.data && r.data.cita) || {};
        var detalleHtml =
          '<div class="p-3 my-3 rounded-3 text-start" style="background:#ecfdf5;border:1px solid #a7f3d0;">' +
            (c.fecha ? '<div class="small mb-1"><strong><i class="bi bi-calendar-event"></i> Fecha y hora:</strong> ' + esc(c.fecha) + ' · ' + esc(c.hora_inicio || '') + ' hrs</div>' : '') +
            (c.tecnologo ? '<div class="small mb-1"><strong><i class="bi bi-person-badge"></i> Tecnólogo:</strong> ' + esc(c.tecnologo) + (c.sucursal ? ' · ' + esc(c.sucursal) : '') + '</div>' : '') +
            '<div class="small mb-2"><strong><i class="bi bi-credit-card"></i> Pago confirmado:</strong> $7.000 CLP (Transbank Webpay)</div>' +
            '<div class="small text-success fw-semibold"><i class="bi bi-gift-fill"></i> ¡Recuerda! Si compras tus lentes en Óptica Matiz Visión, estos $7.000 se descontarán automáticamente (tu cita sale gratis).</div>' +
          '</div>';
        paint(
          'success',
          '¡Cita confirmada y pagada!',
          'Tu reserva clínica fue confirmada en Transbank. Te esperamos en sucursal.',
          [
            { href: '/mis-citas/', text: 'Ver mis citas', primary: true },
            { href: '/catalogo/', text: 'Explorar lentes', primary: false }
          ],
          detalleHtml
        );
      } else {
        var msgCita = (r.data && (r.data.message || r.data.error)) || 'El pago fue anulado o rechazado. El bloque horario seleccionado fue liberado.';
        paint('error', st === 'ANULADA' ? 'Pago de cita anulado' : 'Pago de cita rechazado', msgCita, [
          { href: '/citas/', text: 'Volver a agendar cita', primary: true },
          { href: '/catalogo/', text: 'Ir al catálogo', primary: false }
        ]);
      }
      return;
    }

    var ordenId = r.data && r.data.orden_id;
    var links = [{ href: '/catalogo/', text: 'Ir al catálogo', primary: false }];
    if (ordenId) links.unshift({ href: '/carrito/', text: 'Ver mis pedidos', primary: true });

    if (r.ok && st === 'AUTHORIZED') {
      paint('success', '¡Pago exitoso!', 'Tu compra fue confirmada. Gracias por preferir Óptica Matiz Visión.', links);
    } else {
      var msg = (r.data && (r.data.message || r.data.error)) || 'El pago fue rechazado o no pudo completarse.';
      paint('error', st === 'ANULADA' ? 'Pago anulado' : 'Pago rechazado', msg, [{ href: '/catalogo/', text: 'Volver al catálogo', primary: true }]);
    }
  }).catch(function () {
    var fallbackHref = tipoInit === 'cita' ? '/citas/' : '/catalogo/';
    var fallbackTxt = tipoInit === 'cita' ? 'Volver a citas' : 'Volver al catálogo';
    paint('error', 'Error de conexión', 'No pudimos confirmar tu pago. Si el descuento apareció en tu banco, contacta a soporte.', [
      { href: fallbackHref, text: fallbackTxt, primary: true }
    ]);
  });
})();
