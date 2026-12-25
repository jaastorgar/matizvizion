(function () {
  'use strict';
  var MV = window.MV; if (!MV || !MV.me) return;
  var api = MV.api, toast = MV.toast, esc = MV.escape;
  function fecha(iso){ if(!iso) return '—'; var s=String(iso); var m=s.match(/^(\d{4})-(\d{2})-(\d{2})$/); if(m){ return new Date(+m[1],+m[2]-1,+m[3]).toLocaleDateString('es-CL',{day:'2-digit',month:'short',year:'numeric'}); } try{ return new Date(s).toLocaleDateString('es-CL',{day:'2-digit',month:'short',year:'numeric'}); }catch(e){ return s; } }
  function hora(h){ return String(h || '').slice(0, 5); }
  var TXT = {
    PENDIENTE_PAGO:'Pendiente de pago',
    AGENDADA:'Agendada',
    CONFIRMADA:'Confirmada',
    COMPLETADA:'Completada',
    NO_ASISTIO:'No asistió',
    CANCELADA:'Cancelada'
  };
  var money = new Intl.NumberFormat('es-CL', { style: 'currency', currency: 'CLP', maximumFractionDigits: 0 }).format;

  function redirectToWebpay(url, token) {
    var form = document.createElement('form');
    form.method = 'POST'; form.action = url;
    var input = document.createElement('input');
    input.type = 'hidden'; input.name = 'token_ws'; input.value = token;
    form.appendChild(input); document.body.appendChild(form); form.submit();
  }

  function load(){
    var box = document.getElementById('mcit-list');
    api.get('/appointments/citas/').then(function (r){
      var list = (r.ok && Array.isArray(r.data)) ? r.data : [];
      if (!list.length) { box.innerHTML = '<div class="mv-empty"><span class="ico"><i class="bi bi-heart-pulse"></i></span>No tienes citas agendadas.<br><a class="btn btn-cta btn-sm mt-3" href="/citas/">Agendar una cita</a></div>'; return; }
      box.innerHTML = list.map(function (c){
        var editable = (c.estado === 'AGENDADA' || c.estado === 'CONFIRMADA');
        var pendPago = (c.estado === 'PENDIENTE_PAGO');
        var acc = '';
        if (pendPago) {
          acc = '<button class="btn btn-cta btn-sm" data-pay-cita="' + c.id + '"><i class="bi bi-credit-card"></i> Pagar ' + money(c.monto_consulta || 7000) + '</button>' +
                '<button class="btn btn-outline-mv btn-sm" data-cancel="' + c.id + '"><i class="bi bi-x-lg"></i> Liberar</button>';
        } else if (editable) {
          acc = '<button class="btn btn-cta btn-sm" data-reag="' + c.id + '"><i class="bi bi-calendar-event"></i> Reagendar</button>' +
                '<button class="btn btn-outline-mv btn-sm" data-cancel="' + c.id + '"><i class="bi bi-x-lg"></i> Cancelar</button>';
        }

        var pagoInfo = '';
        if (c.pagada) {
          if (c.descuento_aplicado) {
            pagoInfo = '<div class="small text-success mt-1"><i class="bi bi-gift-fill"></i> Cita gratis aplicada en compra <strong>' + esc(c.orden_descuento_codigo || '') + '</strong></div>';
          } else if (c.estado !== 'CANCELADA') {
            pagoInfo = '<div class="small text-success mt-1"><i class="bi bi-check-circle-fill"></i> Pagada ' + money(c.monto_consulta || 7000) + ' · Crédito disponible al comprar lentes</div>';
          } else {
            pagoInfo = '<div class="small text-muted mt-1"><i class="bi bi-credit-card"></i> Pagada ' + money(c.monto_consulta || 7000) + '</div>';
          }
        } else if (pendPago) {
          pagoInfo = '<div class="small text-warning mt-1"><i class="bi bi-hourglass-split"></i> Reserva temporal esperando pago en Transbank (' + money(c.monto_consulta || 7000) + ')</div>';
        }

        return '<div class="mv-cita-row"><div><div class="mv-cita-when">' + fecha(c.bloque_fecha) + ' · ' + hora(c.bloque_hora_inicio) + '</div><div class="mv-cita-meta">' + esc(c.tecnologo_nombre || '') + ' · ' + esc(c.sucursal_nombre || '') + '</div>' + pagoInfo + '</div><div class="d-flex align-items-center gap-2 flex-wrap"><span class="mv-badge ' + c.estado + '">' + esc(TXT[c.estado] || c.estado) + '</span>' + acc + '</div></div>';
      }).join('');
    });
  }
  document.getElementById('mcit-list').addEventListener('click', function (e){
    var pb = e.target.closest('button[data-pay-cita]');
    if (pb) {
      var cid = Number(pb.getAttribute('data-pay-cita'));
      pb.disabled = true; pb.textContent = 'Conectando…';
      api.post('/payments/webpay/create/', { body: { cita_id: cid } }).then(function (rPago) {
        if (!rPago.ok || !rPago.data || !rPago.data.url || !rPago.data.token) {
          toast((rPago.data && (rPago.data.error || rPago.data.detail)) || 'No se pudo iniciar el pago.', 'error');
          load();
          return;
        }
        redirectToWebpay(rPago.data.url, rPago.data.token);
      });
      return;
    }
    var rg = e.target.closest('button[data-reag]');
    if (rg) { window.location.href = '/citas/?reagendar=' + rg.getAttribute('data-reag'); return; }
    var b = e.target.closest('button[data-cancel]'); if (!b) return;
    if (!confirm('¿Cancelar esta cita? El bloque volverá a quedar disponible.')) return;
    var id = b.getAttribute('data-cancel'); b.disabled = true;
    api.post('/appointments/citas/' + id + '/cancelar/').then(function (r){
      if (r.ok) { toast('Cita cancelada.', 'success'); load(); }
      else { toast((r.data && r.data.error) || 'No se pudo cancelar.', 'error'); b.disabled = false; }
    });
  });
  MV.me().then(function (u){
    if (!u) { location.replace('/login/?next=/mis-citas/'); return; }
    if (u.role === 'VENDEDOR' || u.role === 'ADMIN') { location.replace('/inicio/'); return; }
    load();
  });
})();
