(function () {
  'use strict';
  
var ORDMAP = {};
function normWa(tel){ var d = String(tel||'').replace(/\D/g,''); if (d.length===9) return '56'+d; if (d.length===11 && d.slice(0,2)==='56') return d; if (d.length===10 && d[0]==='0') return '56'+d.slice(1); return ''; }
function openWa(o, extra){ var d = normWa(o.cliente_telefono); if (!d) { if (window.MV && MV.toast) MV.toast('El cliente no tiene telefono registrado; avisale por correo.', 'error'); return; } var items = (o.items||[]).map(function(it){ return it.producto_nombre+' x'+it.cantidad; }).join(', '); var msg = extra || ('Hola! Te escribimos de Optica Matiz Vision respecto a tu pedido '+(o.codigo||'')+'. '+(items?('Productos: '+items+'. '):'')); window.open('https://wa.me/'+d+'?text='+encodeURIComponent(msg),'_blank','noopener'); }
function cancelQuiebre(o){ var prom = (typeof confirmBox==='function') ? confirmBox('¿Cancelar el pedido '+(o.codigo||'')+' por QUIEBRE DE STOCK? Se marcara CANCELADA (no repone stock) y deberas reembolsar por Webpay. Al confirmar se abrira WhatsApp para avisar al cliente.') : Promise.resolve(window.confirm('¿Cancelar el pedido '+(o.codigo||'')+' por quiebre de stock?')); prom.then(function(ok){ if(!ok) return; MV.api.post('/orders/operaciones/'+o.id+'/cancelar-quiebre/', { body:{ motivo:'Quiebre de stock: unidades no disponibles fisicamente.'} }).then(function(r){ if (r.ok) { if (MV.toast) MV.toast('Pedido cancelado. Abriendo WhatsApp para avisar al cliente...','success'); var items=(o.items||[]).map(function(it){ return it.producto_nombre+' x'+it.cantidad; }).join(', '); openWa(o, 'Hola! Te escribimos de Optica Matiz Vision: debimos CANCELAR tu pedido '+(o.codigo||'')+' por quiebre de stock de: '+items+'. El reembolso de $'+(o.total||0)+' se procesara por Webpay en 3-5 dias habiles. Lamentamos las molestias; puedes responder por este canal.'); setTimeout(function(){ location.reload(); }, 1500); } else { if (MV.toast) MV.toast((r.data && r.data.error) || 'No se pudo cancelar.','error'); } }); }); }
var MV = window.MV; if (!MV || !MV.api) { console.error('dashboard.js: MV no disponible'); return; }
  var api = MV.api, auth = MV.auth, toast = MV.toast, esc = MV.escape, fmtRut = MV.formatRut || function (s) { return s; };
  var root = document.getElementById('dash-root');
  function pad(n){ return n < 10 ? '0' + n : '' + n; }
  function todayStr(){ var d = new Date(); return d.getFullYear() + '-' + pad(d.getMonth()+1) + '-' + pad(d.getDate()); }
  function norm(s){ return (s || '').toUpperCase().replace(/[.-\s]/g, ''); }
  function fecha(iso){ if(!iso) return '—'; var s=String(iso).slice(0,10); var m=s.split('-'); if(m.length===3){ return new Date(+m[0],+m[1]-1,+m[2]).toLocaleDateString('es-CL',{day:'2-digit',month:'short',year:'numeric'}); } return s; }
  var NEXT = { 'PAGADA': 'EN_PREPARACION', 'EN_PREPARACION': 'LISTO_PARA_RETIRO', 'LISTO_PARA_RETIRO': 'ENTREGADA', 'ENVIADA': 'ENTREGADA' };
  var LABEL = { 'PAGADA': 'Marcar en preparación', 'EN_PREPARACION': 'Listo para retiro', 'LISTO_PARA_RETIRO': 'Marcar entregada', 'ENVIADA': 'Marcar entregada' };
  var STATE_TXT = { 'PAGADA': 'Pagada', 'EN_PREPARACION': 'En preparación', 'LISTO_PARA_RETIRO': 'Listo para retiro', 'ENVIADA': 'Enviada', 'ENTREGADA': 'Entregada', 'DEVUELTA': 'Devuelta' };
  var money = new Intl.NumberFormat('es-CL', { style: 'currency', currency: 'CLP', maximumFractionDigits: 0 }).format;
var BASE_TXT = { LEGAL:'Legal', FABRICANTE:'Técnica', CONFORT:'Confort' };
  var RES_LABEL = { devolucion:'Devolución del dinero', cambio:'Cambio directo', reparacion:'Reparación gratuita', rehacer:'Re-hacer (multifocal)' };
  var ORD = [], allCitas = [], DEV = [], STOCK_BAJO = [];

  // Estilos de los modales propios (confirm / prompt) - se inyectan una vez
  (function(){
    if (document.getElementById('mv-dlg-css')) return;
    var s = document.createElement('style'); s.id = 'mv-dlg-css';
    s.textContent = '.mv-dlg-ov{position:fixed;inset:0;z-index:2100;display:flex;align-items:center;justify-content:center;background:rgba(17,24,39,.55);backdrop-filter:blur(3px);padding:1rem;}' +
      '.mv-dlg-card{width:100%;max-width:460px;background:var(--white);border-radius:16px;padding:1.5rem 1.6rem;box-shadow:0 30px 70px rgba(17,24,39,.4);}' +
      '.mv-dlg-card h3{font-family:var(--font-head);font-weight:800;color:var(--lead-dark);margin:0 0 .6rem;font-size:1.1rem;}' +
      '.mv-dlg-card p{color:var(--lead-muted,#6B7280);font-size:.92rem;margin:0 0 1.1rem;line-height:1.5;}' +
      '.mv-dlg-card textarea{width:100%;border:1px solid var(--border-color);border-radius:10px;padding:.6rem .7rem;font-family:inherit;font-size:.92rem;box-sizing:border-box;}' +
      '.mv-dlg-card textarea:focus{outline:none;border-color:var(--green-primary);box-shadow:0 0 0 3px rgba(16,185,129,.16);}' +
      '.mv-dlg-foot{display:flex;justify-content:flex-end;gap:.6rem;}';
    document.head.appendChild(s);
  })();

  // Confirmacion propia (reemplaza confirm())
  function confirmBox(message, okLabel) {
    return new Promise(function (resolve) {
      var ov = document.createElement('div'); ov.className = 'mv-dlg-ov';
      ov.innerHTML = '<div class="mv-dlg-card"><h3>Confirmar acción</h3><p>' + message + '</p>' +
        '<div class="mv-dlg-foot"><button class="btn btn-outline-mv btn-sm" id="dlg-no">Cancelar</button>' +
        '<button class="btn btn-cta" id="dlg-yes">' + (okLabel || 'Sí, continuar') + '</button></div></div>';
      document.body.appendChild(ov);
      function done(v){ if (ov.parentNode) ov.parentNode.removeChild(ov); resolve(v); }
      ov.querySelector('#dlg-no').addEventListener('click', function(){ done(false); });
      ov.querySelector('#dlg-yes').addEventListener('click', function(){ done(true); });
      ov.addEventListener('click', function(e){ if (e.target === ov) done(false); });
    });
  }
  // Prompt propio (reemplaza prompt()) -> resuelve el texto o null si cancela
  function promptBox(title, placeholder) {
    return new Promise(function (resolve) {
      var ov = document.createElement('div'); ov.className = 'mv-dlg-ov';
      ov.innerHTML = '<div class="mv-dlg-card"><h3>' + title + '</h3>' +
        '<textarea id="dlg-val" rows="3" placeholder="' + (placeholder || '') + '"></textarea>' +
        '<div class="mv-dlg-foot" style="margin-top:1rem;"><button class="btn btn-outline-mv btn-sm" id="dlg-no">Cancelar</button>' +
        '<button class="btn btn-cta" id="dlg-yes">Aceptar</button></div></div>';
      document.body.appendChild(ov);
      function done(ok, val){ if (ov.parentNode) ov.parentNode.removeChild(ov); resolve(ok ? val : null); }
      ov.querySelector('#dlg-no').addEventListener('click', function(){ done(false); });
      ov.querySelector('#dlg-yes').addEventListener('click', function(){ done(true, ov.querySelector('#dlg-val').value.trim()); });
      ov.addEventListener('click', function(e){ if (e.target === ov) done(false); });
    });
  }
  function consecuencia(res, garNombre) {
    var g = garNombre ? (' bajo <em>' + esc(garNombre) + '</em>') : '';
    if (res === 'devolucion') return '<strong>Devolución del dinero</strong>' + g + '. La orden pasará a <strong>Devuelta</strong> y el stock del producto se repone al inventario.';
    if (res === 'cambio') return '<strong>Cambio directo</strong>' + g + '. No cambia el estado de la orden ni el stock; se registra el cambio.';
    if (res === 'reparacion') return '<strong>Reparación gratuita</strong>' + g + '. No cambia el estado ni el stock; se abre un caso de reparación.';
    return '<strong>Re-hacer (multifocal)</strong>' + g + '. No cambia el estado ni el stock; se genera un trabajo óptico.';
  }

  function layout(){
    root.innerHTML =
      '<h1 class="h3 mb-3"><i class="bi bi-clipboard2-pulse"></i> Panel de operaciones</h1>' +
      '<div class="mv-dash-wrap">' +
        '<aside class="mv-dash-side">' +
          '<button class="mv-side-item active" data-pane="pedidos"><i class="bi bi-box-seam"></i> Pedidos por Entregar</button>' +
          '<button class="mv-side-item" data-pane="devoluciones"><i class="bi bi-arrow-return-left"></i> Devoluciones</button>' +
          '<button class="mv-side-item" data-pane="stock"><i class="bi bi-exclamation-triangle"></i> Stock bajo</button>' +
          '<button class="mv-side-item" data-pane="citas"><i class="bi bi-calendar2-heart"></i> Citas del Día</button>' +
          '<button class="mv-side-item" data-pane="rut"><i class="bi bi-search"></i> Buscar por RUT</button>' +
        '</aside>' +
        '<section>' +
          '<div class="mv-dash-panel" id="pane-pedidos"><h2 class="h5 mb-3">Gestión de entregas</h2><div id="pedidos-body"></div></div>' +
          '<div class="mv-dash-panel d-none" id="pane-devoluciones"><h2 class="h5 mb-3">Mesa de resolución de garantías</h2><p class="text-secondary small mb-3">Abre cada caso para ver el marco de garantía aplicable y elegir la resolución. Solo <em>Devolución</em> mueve el estado de la orden y repone stock; cambio, reparación y re-hacer registran el caso.</p><div id="dev-body"></div></div>' +
          '<div class="mv-dash-panel d-none" id="pane-stock"><h2 class="h5 mb-3">Productos con stock bajo o agotados</h2><div id="stock-body"></div></div>' +
          '<div class="mv-dash-panel d-none" id="pane-citas"><h2 class="h5 mb-3">Citas del día</h2><div id="citas-body"></div></div>' +
          '<div class="mv-dash-panel d-none" id="pane-rut">' +
  '<div class="d-flex justify-content-between align-items-center mb-3 flex-wrap gap-2">' +
    '<div>' +
      '<h2 class="h5 mb-1"><i class="bi bi-search"></i> Búsqueda 360° de cliente</h2>' +
      '<p class="text-secondary small mb-0">Consulta por RUT, correo o nombre para ver la ficha completa del paciente, pedidos, citas y recetas.</p>' +
    '</div>' +
  '</div>' +
  '<div class="input-group mb-3">' +
    '<span class="input-group-text bg-white"><i class="bi bi-person-vcard text-success"></i></span>' +
    '<input type="text" class="form-control" id="rut-input" placeholder="Ej: 7.108.640-2 o correo electrónico..." autocomplete="off" />' +
    '<button class="btn btn-cta" type="button" id="btn-buscar-rut"><i class="bi bi-search"></i> Buscar</button>' +
  '</div>' +
  '<div id="rut-body"></div>' +
'</div>' +
        '</section>' +
      '</div>';
    root.querySelectorAll('.mv-side-item').forEach(function (b){
      b.addEventListener('click', function (){
        root.querySelectorAll('.mv-side-item').forEach(function (x){ x.classList.remove('active'); });
        b.classList.add('active');
        ['pedidos','devoluciones','stock','citas','rut'].forEach(function (p){ document.getElementById('pane-' + p).classList.toggle('d-none', p !== b.getAttribute('data-pane')); });
        if (b.getAttribute('data-pane') === 'rut') {
          var ri = document.getElementById('rut-input');
          if (ri) { ri.focus(); renderRut(ri.value); }
        }
      });
    });
    var ri = document.getElementById('rut-input');
    var btnSearch = document.getElementById('btn-buscar-rut');
    var rutDebounce = null;
    if (ri) {
      ri.addEventListener('input', function (){
        if (fmtRut) ri.value = fmtRut(ri.value);
        clearTimeout(rutDebounce);
        rutDebounce = setTimeout(function (){ renderRut(ri.value); }, 280);
      });
      ri.addEventListener('keypress', function (e){
        if (e.key === 'Enter') {
          clearTimeout(rutDebounce);
          renderRut(ri.value);
        }
      });
    }
    if (btnSearch && ri) {
      btnSearch.addEventListener('click', function (){
        clearTimeout(rutDebounce);
        renderRut(ri.value);
      });
    }
  }

  function renderPedidos(filterRut){
ORDMAP = {}; (filterRut||[]).forEach(function(o){ ORDMAP[o.id]=o; });
    var body = document.getElementById('pedidos-body');
    var fr = norm(filterRut);
    var list = ORD.filter(function (o){ return !fr || norm(o.cliente_rut).indexOf(fr) !== -1 || norm(o.cliente_email).indexOf(fr) !== -1; });
    if (!list.length) { body.innerHTML = '<div class="mv-empty">No hay pedidos para mostrar.</div>'; return; }
    var rows = list.map(function (o){
      var st = o.estado;
      var saldoBtn = (o.modo_pago === 'ABONO' && !o.saldo_cancelado && Number(o.saldo_pendiente) > 0) ? '<button class="btn btn-outline-mv btn-sm me-1" data-saldo="' + o.id + '"><i class="bi bi-cash-coin"></i> Saldo ' + money(o.saldo_pendiente) + '</button>' : '';
    var nextDis = (o.modo_pago === 'ABONO' && !o.saldo_cancelado && st === 'LISTO_PARA_RETIRO') ? ' disabled title="Registra el pago del saldo primero"' : '';
    var telDig = normWa(o.cliente_telefono);
    var waBtn = '<button class="btn btn-outline-mv btn-sm me-1" data-wa="'+o.id+'" title="Avisar por WhatsApp"><i class="bi bi-whatsapp"></i></button>';
    var cancelBtn = (['PAGADA','EN_PREPARACION','LISTO_PARA_RETIRO'].indexOf(st)!==-1) ? '<button class="btn btn-sm me-1" style="background:#fef2f2;color:#b91c1c;border:1px solid #fecaca;" data-cancela="'+o.id+'" title="Cancelar por quiebre de stock"><i class="bi bi-x-octagon"></i> Cancelar</button>' : '';
    var acc = waBtn + cancelBtn + saldoBtn + (NEXT[st] ? '<button class="btn btn-cta btn-sm" data-id="' + o.id + '" data-next="' + NEXT[st] + '"' + nextDis + '>' + esc(LABEL[st]) + '</button>' : '<span class="text-muted">—</span>');
      return '<tr><td data-label="Código"><strong>' + esc(o.codigo || ('#' + o.id)) + '</strong></td><td data-label="Cliente / RUT">' + esc(o.cliente_email) + '<br><small class="text-muted">' + esc(fmtRut(o.cliente_rut) || '—') + '</small></td><td data-label="Estado"><span class="mv-badge ' + st + '">' + esc(STATE_TXT[st] || st) + '</span></td><td data-label="Acción" class="mv-td-actions">' + acc + '</td></tr>';
    }).join('');
    body.innerHTML = '<table class="mv-dash-table"><thead><tr><th>Código</th><th>Cliente / RUT</th><th>Estado</th><th>Acción</th></tr></thead><tbody>' + rows + '</tbody></table>';
  }
  function renderRut(v){
    var body = document.getElementById('rut-body');
    if (!body) return;
    var raw = (v || '').trim();
    if (!raw) {
      body.innerHTML =
        '<div class="p-4 text-center border rounded-3 bg-light" style="background:#fafdfb !important; border:1px dashed #bbf7d0 !important;">' +
          '<div class="mb-3 text-success" style="font-size:2.2rem;"><i class="bi bi-person-lines-fill"></i></div>' +
          '<h5 class="fw-bold text-dark mb-2">Búsqueda 360° de Clientes y Pacientes</h5>' +
          '<p class="text-secondary small mx-auto mb-3" style="max-width:540px;">' +
            'Ingresa el <strong>RUT</strong>, <strong>correo electrónico</strong> o <strong>nombre</strong> del cliente para acceder a toda su información en un solo lugar:' +
          '</p>' +
          '<div class="row g-2 justify-content-center text-start" style="max-width:680px; margin:0 auto;">' +
            '<div class="col-md-6">' +
              '<div class="p-2 border rounded bg-white small d-flex align-items-center gap-2"><i class="bi bi-whatsapp text-success fs-5"></i><div><strong>Ficha y WhatsApp:</strong> contacto directo y datos de despacho.</div></div>' +
            '</div>' +
            '<div class="col-md-6">' +
              '<div class="p-2 border rounded bg-white small d-flex align-items-center gap-2"><i class="bi bi-box-seam text-primary fs-5"></i><div><strong>Pedidos y entregas:</strong> historial de compras, abonos y estado de taller.</div></div>' +
            '</div>' +
            '<div class="col-md-6">' +
              '<div class="p-2 border rounded bg-white small d-flex align-items-center gap-2"><i class="bi bi-calendar2-heart text-danger fs-5"></i><div><strong>Citas médicas:</strong> turnos con tecnólogo y registro de asistencia.</div></div>' +
            '</div>' +
            '<div class="col-md-6">' +
              '<div class="p-2 border rounded bg-white small d-flex align-items-center gap-2"><i class="bi bi-file-earmark-medical text-warning fs-5"></i><div><strong>Recetas ópticas:</strong> graduaciones en archivo y fecha de vigencia.</div></div>' +
            '</div>' +
          '</div>' +
        '</div>';
      return;
    }

    body.innerHTML = '<div class="text-center py-5 text-muted"><div class="spinner-border spinner-border-sm text-success me-2" role="status"></div>Consultando base de datos de clientes...</div>';

    api.get('/accounts/buscar-rut/?q=' + encodeURIComponent(raw)).then(function (r){
      if (!r.ok || !r.data || !Array.isArray(r.data.clientes) || !r.data.clientes.length) {
        body.innerHTML =
          '<div class="p-4 text-center border rounded-3 bg-light">' +
            '<i class="bi bi-search text-muted" style="font-size:2rem;"></i>' +
            '<h6 class="mt-2 fw-bold text-dark">No se encontraron clientes ni registros</h6>' +
            '<p class="text-secondary small mb-0">No hay coincidencias para "<strong>' + esc(raw) + '</strong>". Verifica los dígitos del RUT o prueba buscando por correo electrónico o nombre.</p>' +
          '</div>';
        return;
      }

      var clientes = r.data.clientes;
      var html = '<div class="d-flex flex-column gap-3">';

      clientes.forEach(function (c){
        var tel = c.telefono || '';
        var waDig = normWa(tel);
        var waBtn = waDig
          ? '<a href="https://wa.me/' + waDig + '?text=' + encodeURIComponent('Hola ' + c.nombre_completo + ', te contactamos de Óptica Matiz Visión.') + '" target="_blank" rel="noopener" class="btn btn-sm btn-success text-white"><i class="bi bi-whatsapp"></i> WhatsApp</a>'
          : '<button class="btn btn-sm btn-light border" disabled title="Sin teléfono"><i class="bi bi-whatsapp text-muted"></i> Sin WhatsApp</button>';

        var badgeTipo = c.is_guest
          ? '<span class="badge bg-secondary-subtle text-secondary border ms-1">Invitado</span>'
          : '<span class="badge bg-success-subtle text-success border border-success-subtle ms-1">Cliente Registrado</span>';

        var dirCompleta = [c.direccion, c.comuna, c.region].filter(Boolean).join(', ') || 'No registrada';

        // Pedidos
        var pedidosHtml = '';
        if (c.pedidos && c.pedidos.length) {
          c.pedidos.forEach(function(o){ ORDMAP[o.id] = o; });
          var pRows = c.pedidos.map(function (o){
            var st = o.estado;
            var saldoBtn = (o.modo_pago === 'ABONO' && !o.saldo_cancelado && Number(o.saldo_pendiente) > 0)
              ? '<button class="btn btn-outline-mv btn-sm me-1" data-saldo="' + o.id + '"><i class="bi bi-cash-coin"></i> Saldo ' + money(o.saldo_pendiente) + '</button>'
              : '';
            var nextDis = (o.modo_pago === 'ABONO' && !o.saldo_cancelado && st === 'LISTO_PARA_RETIRO') ? ' disabled title="Registra el pago del saldo primero"' : '';
            var cancelBtn = (['PAGADA','EN_PREPARACION','LISTO_PARA_RETIRO'].indexOf(st)!==-1)
              ? '<button class="btn btn-sm me-1" style="background:#fef2f2;color:#b91c1c;border:1px solid #fecaca;" data-cancela="' + o.id + '" title="Cancelar por quiebre de stock"><i class="bi bi-x-octagon"></i> Cancelar</button>'
              : '';
            var acc = cancelBtn + saldoBtn + (NEXT[st] ? '<button class="btn btn-cta btn-sm" data-id="' + o.id + '" data-next="' + NEXT[st] + '"' + nextDis + '>' + esc(LABEL[st]) + '</button>' : '<span class="text-muted">—</span>');
            var prods = (o.items || []).map(function (it){ return esc(it.producto) + ' ×' + it.cantidad; }).join(', ') || 'Productos ópticos';

            var descTag = Number(o.descuento_cita) > 0 ? '<small class="text-success d-block"><i class="bi bi-gift"></i> Dcto. cita −' + money(o.descuento_cita) + '</small>' : '';
            return '<tr>' +
              '<td data-label="Código"><strong>' + esc(o.codigo) + '</strong><br><small class="text-muted">' + esc(o.fecha) + '</small></td>' +
              '<td data-label="Productos">' + prods + '</td>' +
              '<td data-label="Total"><strong>' + money(o.total) + '</strong>' + descTag + (o.modo_pago === 'ABONO' ? ' <small class="text-muted d-block">(Abono 50%)</small>' : '') + '</td>' +
              '<td data-label="Estado"><span class="mv-badge ' + st + '">' + esc(STATE_TXT[st] || st) + '</span></td>' +
              '<td data-label="Acción" class="mv-td-actions">' + acc + '</td>' +
            '</tr>';
          }).join('');
          pedidosHtml = '<table class="mv-dash-table"><thead><tr><th>Código / Fecha</th><th>Detalle de lentes</th><th>Total</th><th>Estado</th><th>Acción</th></tr></thead><tbody>' + pRows + '</tbody></table>';
        } else {
          pedidosHtml = '<div class="small text-muted py-2"><i class="bi bi-info-circle me-1"></i> No tiene pedidos registrados en tienda web.</div>';
        }

        // Citas
        var citasHtml = '';
        if (c.citas && c.citas.length) {
          citasHtml = c.citas.map(function (ci){
            var st = ci.estado;
            var acc = '';
            var pasada = (ci.fecha && ci.fecha < todayStr());
            if ((st === 'AGENDADA' || st === 'CONFIRMADA') && !pasada) {
              acc = '<div class="mv-cita-actions mt-1">' +
                '<button class="ok" data-cita="' + ci.id + '" data-cstate="COMPLETADA">✓ Asistió</button>' +
                '<button class="no" data-cita="' + ci.id + '" data-cstate="NO_ASISTIO">✗ No asistió</button>' +
                '<button class="cancel" data-cita="' + ci.id + '" data-cstate="CANCELADA">Cancelar</button>' +
              '</div>';
            }
            var pagoTag = ci.pagada
              ? (ci.descuento_aplicado
                  ? '<small class="text-success d-block"><i class="bi bi-gift"></i> Dcto. aplicado (' + esc(ci.orden_descuento_codigo || '') + ')</small>'
                  : '<small class="text-success d-block"><i class="bi bi-credit-card"></i> Pagada ' + money(ci.monto_consulta || 7000) + '</small>')
              : (st === 'PENDIENTE_PAGO' ? '<small class="text-warning d-block">Pend. pago Transbank</small>' : '');
            return '<div class="mv-cita-row py-2">' +
              '<div>' +
                '<strong><i class="bi bi-calendar-event text-success me-1"></i> ' + esc(ci.fecha) + ' a las ' + esc(ci.hora) + ' hrs</strong><br>' +
                '<small class="text-muted">' + esc(ci.tecnologo) + ' · ' + esc(ci.sucursal) + '</small>' +
                pagoTag +
                acc +
              '</div>' +
              '<div class="text-end">' +
                '<span class="mv-badge ' + st + '">' + esc((st === 'CANCELADA' && pasada) ? 'Cancelada (Inasistencia)' : (STATE_TXT[st] || st)) + '</span>' +
              '</div>' +
            '</div>';
          }).join('');
        } else {
          citasHtml = '<div class="small text-muted py-2"><i class="bi bi-info-circle me-1"></i> No registra citas médicas agendadas.</div>';
        }

        // Recetas
        var recetasHtml = '';
        if (c.recetas && c.recetas.length) {
          recetasHtml = '<div class="d-flex flex-wrap gap-2 mt-1">' + c.recetas.map(function (re){
            var btnLink = re.archivo_url
              ? '<a href="' + esc(re.archivo_url) + '" target="_blank" rel="noopener" class="btn btn-sm btn-outline-mv"><i class="bi bi-eye"></i> Ver receta</a>'
              : '<span class="text-muted small">Sin archivo</span>';
            return '<div class="border rounded p-2 bg-light d-flex align-items-center justify-content-between gap-3 flex-grow-1" style="max-width:340px;">' +
              '<div>' +
                '<strong>' + esc(re.nombre) + '</strong><br>' +
                '<small class="text-muted">' + esc(re.tipo) + ' · ' + esc(re.fecha) + '</small>' +
              '</div>' +
              btnLink +
            '</div>';
          }).join('') + '</div>';
        } else {
          recetasHtml = '<div class="small text-muted py-2"><i class="bi bi-info-circle me-1"></i> No registra recetas médicas en su archivo.</div>';
        }

        html +=
          '<div class="card border rounded-3 shadow-sm mb-3" style="border-color:#e5e7eb !important;">' +
            '<div class="card-header bg-white py-3 border-bottom d-flex justify-content-between align-items-center flex-wrap gap-2">' +
              '<div>' +
                '<h3 class="h5 mb-1 font-head text-dark">' + esc(c.nombre_completo) + badgeTipo + '</h3>' +
                '<div class="d-flex flex-wrap gap-2 align-items-center small text-muted">' +
                  '<span><i class="bi bi-person-badge text-success"></i> RUT: <strong>' + esc(fmtRut(c.rut) || 'Sin registrar') + '</strong></span>' +
                  '<span>·</span>' +
                  '<span><i class="bi bi-envelope"></i> ' + esc(c.email) + '</span>' +
                  '<span>·</span>' +
                  '<span><i class="bi bi-telephone"></i> ' + esc(c.telefono || 'Sin teléfono') + '</span>' +
                '</div>' +
                '<div class="small text-muted mt-1"><i class="bi bi-geo-alt"></i> ' + esc(dirCompleta) + '</div>' +
              '</div>' +
              '<div>' + waBtn + '</div>' +
            '</div>' +
            '<div class="card-body p-3">' +
              '<div class="mb-3">' +
                '<h4 class="h6 font-head text-success mb-2"><i class="bi bi-box-seam me-1"></i> Historial de pedidos y compras (' + (c.pedidos ? c.pedidos.length : 0) + ')</h4>' +
                pedidosHtml +
              '</div>' +
              '<hr class="my-3 text-muted">' +
              '<div class="row g-3">' +
                '<div class="col-md-7">' +
                  '<h4 class="h6 font-head text-success mb-2"><i class="bi bi-calendar2-heart me-1"></i> Citas médicas (' + (c.citas ? c.citas.length : 0) + ')</h4>' +
                  citasHtml +
                '</div>' +
                '<div class="col-md-5">' +
                  '<h4 class="h6 font-head text-success mb-2"><i class="bi bi-file-earmark-medical me-1"></i> Recetas ópticas (' + (c.recetas ? c.recetas.length : 0) + ')</h4>' +
                  recetasHtml +
                '</div>' +
              '</div>' +
            '</div>' +
          '</div>';
      });

      html += '</div>';
      body.innerHTML = html;
    }).catch(function (err){
      console.error(err);
      body.innerHTML = '<div class="mv-empty text-danger">Error de comunicación con el servidor al buscar el cliente.</div>';
    });
  }

  function renderDevoluciones(){
    var body = document.getElementById('dev-body');
    var pend = DEV.filter(function (d){ return d.estado === 'PENDIENTE'; });
    if (!pend.length) { body.innerHTML = '<div class="mv-empty">No hay devoluciones pendientes.</div>'; return; }
    body.innerHTML = pend.map(function (d){
      return '<div class="mv-dev-card" data-devcard="' + d.id + '">' +
        '<div class="mv-dev-head"><div><strong>' + esc(d.orden_codigo || ('#' + d.orden)) + '</strong> · ' + esc(d.cliente_email || '') +
        '<div class="mv-dev-motivo"><i class="bi bi-chat-left-text"></i> ' + esc(d.motivo || '') + '</div>' +
        '<div class="mv-dev-motivo"><i class="bi bi-box-seam"></i> ' + (d.items_detalle || []).map(function (it){ var q = (it.cantidad_devuelta != null ? it.cantidad_devuelta : it.cantidad); return esc(it.nombre) + ' ×' + q + (q !== it.cantidad ? ' de ' + it.cantidad : ''); }).join(', ') + '</div></div>' +
        '<div class="mv-dev-actions"><button class="btn btn-cta btn-sm" data-dev-open="' + d.id + '"><i class="bi bi-shield-check"></i> Resolver con garantía</button>' +
        '<button class="btn btn-outline-mv btn-sm" data-dev-rech="' + d.id + '"><i class="bi bi-x-lg"></i> Rechazar</button></div></div>' +
        '<div class="mv-res-detail" id="res-detail-' + d.id + '" hidden></div></div>';
    }).join('');
  }

  function openResPanel(id){
    var detail = document.getElementById('res-detail-' + id); if (!detail) return;
    var d = DEV.filter(function (x){ return String(x.id) === String(id); })[0]; if (!d) return;
    detail.hidden = false;
    detail.innerHTML = '<div class="mv-res-loading">Cargando marco de garantía…</div>';
    api.get('/orders/garantias-marco/?orden=' + d.orden).then(function (r){
      if (!r.ok || !r.data) { detail.innerHTML = '<div class="mv-res-note err">No se pudo cargar el marco de garantía.</div>'; return; }
      var g = r.data.garantias || [];
      var vig = g.filter(function (x){ return x.vigente; });
      var map = {};
      ['devolucion','cambio','reparacion','rehacer'].forEach(function (res){
        var hit = null;
        for (var i = 0; i < vig.length; i++) { if (vig[i]['permite_' + res]) { hit = vig[i]; break; } }
        map[res] = hit;
      });
      detail.dataset.res = ''; detail.dataset.gar = '';
      detail._map = map;
      var fichas = g.length ? g.map(function (x){
        var cls = x.vigente ? (x.dias_restantes <= 7 ? 'warn' : 'ok') : 'exp';
        var pct = x.plazo_dias_max > 0 ? Math.max(0, Math.min(100, Math.round(x.dias_restantes / x.plazo_dias_max * 100))) : 0;
        if (!x.vigente) pct = 0;
        return '<div class="mv-res-gar" data-base="' + esc(x.base) + '">' +
          '<div class="mv-res-gar-top"><span class="mv-res-gar-name">' + esc(x.nombre) + '</span><span class="mv-res-gar-base ' + esc(x.base) + '">' + esc(BASE_TXT[x.base] || x.base) + '</span></div>' +
          '<div class="mv-res-bar ' + cls + '"><span style="width:' + pct + '%"></span></div>' +
          '<div class="mv-res-gar-meta"><span>' + esc(x.plazo_label || '') + '</span><span>' + (x.vigente ? ('vence ' + esc(fecha(x.vence_en))) : 'vencida') + '</span></div></div>';
      }).join('') : '<div class="mv-res-note">Sin políticas cargadas. Ejecuta <code>seed_garantias</code>.</div>';
      var chips = ['devolucion','cambio','reparacion','rehacer'].map(function (res){
        var ok = !!map[res];
        return '<button type="button" class="mv-res-chip" data-res="' + res + '"' + (ok ? '' : ' disabled') + ' title="' + (ok ? ('Amparado por: ' + esc(map[res].nombre)) : 'Sin garantía vigente que lo permita') + '"><i class="bi bi-check2-circle"></i> ' + esc(RES_LABEL[res]) + '</button>';
      }).join('');
      detail.innerHTML =
        '<div class="mv-res-kicker"><i class="bi bi-shield-check"></i> Marco de garantía de esta compra</div>' +
        '<div class="mv-res-gar-grid">' + fichas + '</div>' +
        '<div class="mv-res-kicker" style="margin-top:1rem;"><i class="bi bi-hand-index"></i> Resolución a aplicar</div>' +
        '<div class="mv-res-chips">' + chips + '</div>' +
        '<div class="mv-res-consec" id="res-consec-' + id + '" hidden></div>' +
        '<div class="mv-res-foot"><button class="btn btn-cta" data-res-apr="' + id + '" disabled><i class="bi bi-check-lg"></i> Aprobar con esta resolución</button>' +
        '<button class="btn btn-outline-mv btn-sm" data-res-close="' + id + '">Cerrar</button></div>';
      if (!vig.length) {
        var c = detail.querySelector('.mv-res-consec'); c.hidden = false; c.className = 'mv-res-consec err';
        c.innerHTML = '<i class="bi bi-calendar-x"></i> Ninguna garantía está vigente para esta compra hoy. Solo procede <strong>Rechazar</strong> (o evaluar fuera de garantía).';
      }
    });
  }

  function renderStock(){
    var body = document.getElementById('stock-body');
    if (!STOCK_BAJO.length) { body.innerHTML = '<div class="mv-empty">No hay productos con stock bajo. ¡Buen trabajo!</div>'; return; }
    var rows = STOCK_BAJO.map(function (p){
      var tag = p.stock <= 0 ? '<span class="mv-badge CANCELADA">AGOTADO</span>' : '<span class="mv-badge EN_PREPARACION">BAJO</span>';
      return '<tr><td data-label="Producto"><strong>' + esc(p.nombre) + '</strong></td><td data-label="SKU">' + esc(p.sku || '—') + '</td><td data-label="Stock">' + p.stock + '</td><td data-label="Mínimo">' + (p.stock_minimo != null ? p.stock_minimo : '—') + '</td><td data-label="Estado">' + tag + '</td></tr>';
    }).join('');
    body.innerHTML = '<table class="mv-dash-table"><thead><tr><th>Producto</th><th>SKU</th><th>Stock</th><th>Mínimo</th><th>Estado</th></tr></thead><tbody>' + rows + '</tbody></table>';
  }
  function renderCitas(){
    var body = document.getElementById('citas-body');
    var hoy = todayStr();
    var list = allCitas.filter(function (c){ return c.bloque_fecha === hoy; });
    if (!list.length) { body.innerHTML = '<div class="mv-empty">No hay citas para hoy.</div>'; return; }
    body.innerHTML = list.map(function (c){
      var st = c.estado;
      var acc = '';
      if (st === 'AGENDADA' || st === 'CONFIRMADA') {
        acc = '<div class="mv-cita-actions">' +
          '<button class="ok" data-cita="' + c.id + '" data-cstate="COMPLETADA">✓ Asistió</button>' +
          '<button class="no" data-cita="' + c.id + '" data-cstate="NO_ASISTIO">✗ No asistió</button>' +
          '<button class="cancel" data-cita="' + c.id + '" data-cstate="CANCELADA">Cancelar</button>' +
        '</div>';
      }
      var nom = c.cliente_nombre ? (esc(c.cliente_nombre) + ' · ') : '';
      var rut = c.cliente_rut ? (' <span class="badge bg-light text-dark border ms-1">' + esc(fmtRut(c.cliente_rut)) + '</span>') : '';
      var tel = c.cliente_telefono ? (' <small class="text-muted"><i class="bi bi-telephone"></i> ' + esc(c.cliente_telefono) + '</small>') : '';
      var pagoC = c.pagada
        ? (c.descuento_aplicado
            ? ' · <span class="text-success small"><i class="bi bi-gift"></i> Dcto. aplicado</span>'
            : ' · <span class="text-success small"><i class="bi bi-credit-card"></i> Pagada ' + money(c.monto_consulta || 7000) + '</span>')
        : (st === 'PENDIENTE_PAGO' ? ' · <span class="text-warning small">Pend. pago</span>' : '');
      return '<div class="mv-cita-row"><div><strong>' + nom + esc(c.cliente_email) + rut + '</strong>' + tel + '<br><small class="text-muted">' + esc(c.tecnologo_nombre) + ' · ' + esc(c.sucursal_nombre) + '</small>' + pagoC + acc + '</div><div class="text-end"><div>' + esc(String(c.bloque_hora_inicio).slice(0,5)) + '</div><span class="mv-badge ' + st + '">' + esc(st) + '</span></div></div>';
    }).join('');
  }

  root.addEventListener('click', function (e){
    var b = e.target.closest('button[data-next]');
    if (b) {
      var id = b.getAttribute('data-id'), next = b.getAttribute('data-next');
      b.disabled = true;
      api.patch('/orders/operaciones/' + id + '/actualizar-entrega/', { body: { estado: next } }).then(function (r){
        if (r.ok) { toast('Estado actualizado.', 'success'); loadAll(); }
        else { toast((r.data && r.data.error) || 'No se pudo actualizar.', 'error'); b.disabled = false; }
      });
      return;
    }
    var sb = e.target.closest('button[data-saldo]');
    if (sb) {
      var sid = sb.getAttribute('data-saldo');
      confirmBox('¿Confirmas que el cliente canceló el saldo restante en tienda? Esto habilita marcar la orden como entregada.', 'Confirmar saldo').then(function (ok) {
        if (!ok) return;
        sb.disabled = true;
        api.post('/orders/operaciones/' + sid + '/confirmar-saldo/', {}).then(function (r) {
          if (r.ok) { toast('Saldo registrado como cancelado.', 'success'); loadAll(); }
          else { toast((r.data && r.data.error) || 'No se pudo confirmar el saldo.', 'error'); sb.disabled = false; }
        });
      });
      return;
    }
    var c = e.target.closest('button[data-cita]');
    if (c) {
      var cid = c.getAttribute('data-cita'), cst = c.getAttribute('data-cstate');
      c.disabled = true;
      api.patch('/appointments/citas/' + cid + '/marcar/', { body: { estado: cst } }).then(function (r){
        if (r.ok) { toast('Cita actualizada.', 'success'); loadAll(); }
        else { toast((r.data && r.data.error) || 'No se pudo actualizar la cita.', 'error'); c.disabled = false; }
      });
      return;
    }
    var op = e.target.closest('button[data-dev-open]');
    if (op) { openResPanel(op.getAttribute('data-dev-open')); return; }
    var cl = e.target.closest('button[data-res-close]');
    if (cl) { var dt = document.getElementById('res-detail-' + cl.getAttribute('data-res-close')); if (dt) dt.hidden = true; return; }
    var ch = e.target.closest('.mv-res-chip');
    if (ch && !ch.disabled) {
      var card = ch.closest('.mv-dev-card'); var cid2 = card.getAttribute('data-devcard');
      var detail = document.getElementById('res-detail-' + cid2);
      detail.querySelectorAll('.mv-res-chip').forEach(function (x){ x.classList.toggle('active', x === ch); });
      var res = ch.getAttribute('data-res');
      var hit = detail._map ? detail._map[res] : null;
      detail.dataset.res = res;
      detail.dataset.gar = hit ? hit.codigo : '';
      var c2 = document.getElementById('res-consec-' + cid2);
      c2.hidden = false; c2.className = 'mv-res-consec';
      c2.innerHTML = '<i class="bi bi-info-circle"></i> ' + consecuencia(res, hit ? hit.nombre : '');
      var apr = detail.querySelector('[data-res-apr]'); if (apr) apr.disabled = false;
      return;
    }
    var ap = e.target.closest('[data-res-apr]');
    if (ap && !ap.disabled) {
      var id2 = ap.getAttribute('data-res-apr');
      var det = document.getElementById('res-detail-' + id2);
      var res2 = det.dataset.res, gar = det.dataset.gar;
      if (!res2) { toast('Elige una resolución antes de aprobar.', 'error'); return; }
      confirmBox('¿Aprobar como "' + RES_LABEL[res2] + '"? ' + (res2 === 'devolucion' ? 'El stock se repone y la orden pasa a Devuelta.' : 'Se registra el caso sin mover el estado de la orden.'), 'Aprobar').then(function (ok){
        if (!ok) return;
        ap.disabled = true;
        api.post('/orders/devoluciones/' + id2 + '/aprobar/', { body: { resolucion: res2, garantia_aplicada: gar } }).then(function (r){
          if (r.ok) { toast('Resuelto como ' + RES_LABEL[res2] + '.', 'success'); loadAll(); }
          else { toast((r.data && r.data.error) || 'No se pudo aprobar.', 'error'); ap.disabled = false; }
        });
      });
      return;
    }
    var dr = e.target.closest('button[data-dev-rech]');
    if (dr) {
      promptBox('Motivo del rechazo', 'Motivo (opcional)').then(function (motivo){
        if (motivo === null) return;
        dr.disabled = true;
        api.post('/orders/devoluciones/' + dr.getAttribute('data-dev-rech') + '/rechazar/', { body: { motivo_rechazo: motivo } }).then(function (r){
          if (r.ok) { toast('Devolución rechazada.', 'success'); loadAll(); }
          else { toast((r.data && r.data.error) || 'No se pudo rechazar.', 'error'); dr.disabled = false; }
        });
      });
    }
  });

  function loadAll(){
    Promise.all([
      api.get('/orders/operaciones/'),
      api.get('/appointments/citas/'),
      api.get('/orders/devoluciones/'),
      api.get('/store/productos/')
    ]).then(function (res){
      ORD = (res[0].ok && Array.isArray(res[0].data)) ? res[0].data : [];
      allCitas = (res[1].ok && Array.isArray(res[1].data)) ? res[1].data : [];
      DEV = (res[2].ok && Array.isArray(res[2].data)) ? res[2].data : [];
      var productos = (res[3].ok && Array.isArray(res[3].data)) ? res[3].data : [];
      STOCK_BAJO = productos.filter(function (p){ return p.stock_bajo === true; }).sort(function (a, b){ return a.stock - b.stock; });
      renderPedidos(''); renderCitas(); renderDevoluciones(); renderStock();
    });
  }

  if (!auth.isAuthenticated()) { window.location.href = '/login/?next=/panel/'; return; }
  api.get('/accounts/me/').then(function (r){
    if (!r.ok || !r.data || (r.data.role !== 'VENDEDOR' && r.data.role !== 'ADMIN')) {
      root.innerHTML = '<div class="mv-empty">⛔ Acceso denegado. Este panel es solo para vendedores y administradores.</div>';
      return;
    }
    layout(); loadAll();
  });

// Delegado global (capture) para botones WhatsApp y Cancelar del panel
document.addEventListener('click', function (e) {
  var el = (e.target && e.target.closest) ? e.target.closest('button[data-wa], button[data-cancela]') : null;
  if (!el) return;
  e.stopPropagation(); e.preventDefault();
  if (el.hasAttribute('data-wa')) { var ow = ORDMAP[el.getAttribute('data-wa')]; if (ow) openWa(ow); return; }
  var oc = ORDMAP[el.getAttribute('data-cancela')]; if (oc) cancelQuiebre(oc);
}, true); // mv-panel-delegado
})();