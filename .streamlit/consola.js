export default function consola({parentElement, data: d, setTriggerValue}) {
    const root = parentElement.querySelector('#globex')
    if (!root || !d) return
    const $ = selector => root.querySelector(selector)
    const s = root.globex ??= {
        filters: {q:'', estado:'', asesor:'', servicio:'', periodo:'', desde:'', hasta:''},
        drafts: new Map(), search:'', kpi:'', order:'prioridad', graph:'Estados',
        modal:'', lastSelected:null, pending:null, info:!d.movil && innerWidth >= 1200
    }
    const f = s.filters
    const selected = d.filas.find(c=>c.id===d.seleccion)
    const detail = d.detalle
    const active = d.vista
    const mobile = d.movil || innerWidth < 790
    const e = x => String(x ?? '').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[c])
    const money = x => Number(x)>0 ? 'USD '+ Number(x).toLocaleString('en-US',{minimumFractionDigits:2,maximumFractionDigits:2}) : '—'
    const norm = x => String(x||'').normalize('NFD').replace(/[\u0300-\u036f]/g,'').toLowerCase()
    const time = x => x ? x.slice(11,16) : ''
    const stamp = x => x ? (x.slice(0,10)===d.hoy?'':x.slice(8,10)+'/'+x.slice(5,7)+' · ')+time(x):'—'
    const elapsed = c => c.min==null?'Sin actividad':c.min<1?'Ahora':c.min<60?c.min+' min':c.min<1440?Math.floor(c.min/60)+' h':Math.floor(c.min/1440)+' d'
    const initials = x => e((x||'?').trim().split(/\s+/).slice(0,2).map(n=>n[0]).join('').toUpperCase())
    const paths = {
        panel:'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',
        bandeja:'M3 4h18v13H9l-6 4z M7 9h10 M7 13h6',
        tabla:'M3 4h18v16H3z M3 9h18 M3 14h18 M9 9v11',
        metricas:'M4 20V10m5 10V4m6 16v-7m5 7V7',
        salir:'M10 4H4v16h6 M9 12h12m-5-5 5 5-5 5',
        refresh:'M20 10A8 8 0 1 0 19 17M20 4v6h-6',
        buscar:'M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0Zm-2 5 6 6',
        info:'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0ZM12 11v6m0-10v.4',
        cerrar:'M5 5l14 14 M5 19 19 5', atras:'M20 12H4m7-7-7 7 7 7',
        send:'M2 3l20 9-20 9 4-9zM6 12h16', more:'M4 12h.5M12 12h.5m7.5 0h.5',
        reloj:'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0ZM12 6v6l4 2',
        asesor:'M16 8a4 4 0 1 1-8 0 4 4 0 0 1 8 0ZM4 21v-2a6 6 0 0 1 6-5h4a6 6 0 0 1 6 5v2',
        doc:'M5 2h10l4 4v16H5z M14 2v5h5 M9 11h6 M9 15h6',
        descargar:'M12 3v12m-5-5 5 5 5-5 M4 16v5h16v-5',
        ajuste:'M3 7h5m4 0h9M3 17h10m4 0h4M8 5h4v4H8zM13 15h4v4h-4z',
        fin:'M4 12l5 5L20 6', copiar:'M9 8h11v13H9zM15 5V3H4v13h2',
        menu:'M3 5h18M3 12h18M3 19h18', arrow:'M9 5l7 7-7 7'
    }
    const icon = k => `<svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="${k==='more'?3:1.7}" stroke-linecap="round" stroke-linejoin="round"><path d="${paths[k]}"/></svg>`
    const button = (action,label,symbol='',cls='',value='')=>`<button type="button" class="${cls}" data-act="${action}" data-value="${e(value)}">${symbol?icon(symbol):''}${e(label)}</button>`
    const ib = (action,label,symbol,value='')=>`<button type="button" class="icon-button" title="${e(label)}" aria-label="${e(label)}" data-act="${action}" data-value="${e(value)}">${icon(symbol)}</button>`
    const select = (key,label,list,value,placeholder='')=>`<select id="sel-${key}" data-key="${key}" aria-label="${e(label)}" title="${e(label)}">${placeholder?`<option value="">${e(placeholder)}</option>`:''}${list.map(el=>{
        const [v,l] = Array.isArray(el)?el:[el,el]
        return `<option value="${e(v)}" ${v===value?'selected':''}>${e(l)}</option>`
    }).join('')}</select>`
    const sections = {panel:'Dashboard',bandeja:'Conversaciones',tabla:'Tabla de chats',metricas:'Métricas'}
    const groups = {bot:'Globix',espera:'Pendiente de asesor',humano:'En atención',cerrado:'Cerrado'}
    const flags = {bot:'bot',espera:'waiting',humano:'human',cerrado:'closed'}
    const metrics = {prioridad:'Atención prioritaria',total:'Conversaciones',espera:'Pendientes de asesor',sin:'Sin respuesta',humano:'Atención humana',cot:'Chats con cotización',demora:'Sin respuesta ≥ 15 min',derivados:'Requieren asesor',tarde:'Esperan más de 45 min',compra:'Quiere comprar'}
    const has = (c,k) => {
        if(k==='prioridad') return has(c,'espera')||has(c,'demora')||has(c,'compra')&&c.pendiente
        if (k==='cot') return c.total>0
        if (k==='sin') return c.pendiente
        if (k==='demora') return c.pendiente && c.min>=15
        if (k==='derivados') return c.estado==='Listo para Asesor'
        if (k==='tarde') return has(c,'derivados') && c.min>45
        if (k==='compra') return has(c,'derivados') && c.compra
        if (k==='espera' || k==='humano') return !!c.dias && c.grupo===k
        return true
    }
    const dateMinus = n=>new Date(Date.parse(d.hoy+'T12:00:00Z')-n*86400000).toISOString().slice(0,10)
    const inPeriod = date=>!f.periodo || (f.periodo==='rango'?(!f.desde||date>=f.desde)&&(!f.hasta||date<=f.hasta):date>=dateMinus(+f.periodo-1)&&date<=d.hoy)
    const filtered = d.filas.filter(c=>(!f.estado||f.estado===c.estado||f.estado===c.grupo)
        &&(!f.asesor||f.asesor===(c.asesor||'-'))&&(!f.servicio||f.servicio===c.servicio)
        &&(!f.q||norm(c.nombre+' '+c.id).includes(norm(f.q.trim())))
        &&(!f.periodo||c.dias?.some(inPeriod)))
    const visible = filtered.filter(c=>has(c,s.kpi))
    if (s.order==='recientes') visible.sort((a,b)=>b.hora.localeCompare(a.hora))
    if (s.order==='nombre') visible.sort((a,b)=>a.nombre.localeCompare(b.nombre,'es'))
    const current = mobile&&!s.abiertoMovil ? null : visible.find(c=>c.id===d.seleccion)
    const services = [...new Set(d.filas.map(c=>c.servicio))].sort()
    const owners = [...new Set([...d.asesores,...d.filas.map(c=>c.asesor).filter(Boolean)])]
    const status = c=>`<span class="badge ${flags[c.grupo]}">${groups[c.grupo]}</span>`
    const alert = c=>has(c,'compra')?'<span class="buyer">Quiere comprar</span>':''
    const empty = text=>`<p class="no-results">${e(text)}</p>`
    function filters(list=false){
        return `<div class="${list?'filtros-lista':'report-filters'}">
            <div class="buscador">${icon('buscar')}<input id="buscar" type="search" data-key="q" value="${e(f.q)}" placeholder="Buscar nombre o ID" aria-label="Buscar nombre o ID"></div>
            ${!list?select('periodo','Periodo',[['1','Hoy'],['7','Últimos 7 días'],['14','Últimos 14 días'],['30','Últimos 30 días'],['rango','Rango personalizado']],f.periodo,'Todo el historial'):''}
            ${select('estado','Estado',[['Atendido por Bot','Globix'],['Listo para Asesor','Requiere asesor'],['espera','Pendiente de asesor'],['humano','En atención'],['Cerrado','Cerrado']],f.estado,'Todos los estados')}
            ${select('asesor','Asesor',[['-','Sin asignar'],...owners],f.asesor,'Todos los asesores')}
            ${select('servicio','Servicio',services,f.servicio,'Todos los servicios')}
            ${active!=='panel'?select('orden','Orden',[['prioridad','Prioridad'],['recientes','Recientes'],['nombre','Nombre']],s.order):''}
            ${!list&&f.periodo==='rango'?`<input type="date" data-key="desde" aria-label="Desde" max="${e(f.hasta||d.hoy)}" value="${e(f.desde)}"><input type="date" data-key="hasta" aria-label="Hasta" min="${e(f.desde)}" max="${d.hoy}" value="${e(f.hasta)}">`:''}
            ${Object.values(f).some(Boolean)?button('limpiar','Limpiar filtros','cerrar','limpiar'):''}
            </div>${list&&f.periodo?button('periodoOff',f.periodo==='rango'?'Rango de fechas':f.periodo==='1'?'Hoy':f.periodo+' días','cerrar','kpi-filter'):''}${s.kpi?button('quitar',metrics[s.kpi]+' · '+visible.length,'cerrar','kpi-filter'):''}`
    }
    function sidebar(){
        const nav = k=>button(k,sections[k],k,'nav-item '+(active===k?'active':''))
        return `<aside class="navigation">
        <div class="brand"><img src="${d.logo}" alt="Globex Courier"><span>Atención por WhatsApp</span></div>
        <nav aria-label="Secciones">${nav('panel')}<div class="nav-title">ATENCIÓN</div>${nav('bandeja')}${nav('tabla')}
        ${d.admin?`<div class="nav-title">ADMINISTRACIÓN</div>${nav('metricas')}`:''}</nav>
        <div class="nav-bottom">
          ${d.prueba?'<span class="test-label">Prueba local</span>':''}
          <div class="user-card"><span class="avatar">${initials(d.usuario)}</span><div><strong>${e(d.usuario)}</strong><small>${d.admin?'Administrador':'Asesor'}</small></div></div>
          ${button('ajustes','Preferencias','ajuste','nav-item')}${button('salir','Cerrar sesión','salir','nav-item')}
        </div></aside>`
    }
    function bar(){
        return `<header class="topbar"><div class="top-status"><span class="menu-movil">${ib('menu','Menú','menu')}</span><h1>${active==='panel'?'Dashboard de atención':active==='metricas'?'Métricas de Globix':sections[active]}</h1></div>
        <div class="top-status"><i class="dot ${d.error?'offline':'online'}"></i><span>${d.error?'Sin conexión':d.auto?'Conectado':'Manual'}</span>
        <span class="sync">${e(d.actualizado)} · Lima</span>${ib('actualizar','Actualizar','refresh')}</div></header>`
    }
    function card(c){
        return `<button class="chat-item ${c.id===d.seleccion?'selected':''}" data-act="abrir" data-value="${e(c.id)}">
            <span class="avatar">${initials(c.nombre)}</span><span class="chat-text">
            <span class="chat-title"><strong>${e(c.nombre)}</strong><small class="chat-time ${c.min>45&&c.pendiente?'late':''}" title="${e(stamp(c.hora))}">${elapsed(c)}</small></span>
            <span class="extracto">${e(c.preview||c.servicio)}</span>
            <span class="chat-tags">${alert(c)||status(c)}<span>${e(c.asesor||'Sin asignar')}</span></span></span></button>`
    }
    function list(){
        return `<section class="conversation-list">
            <div class="list-heading"><strong>Conversaciones</strong><small>${visible.length} contactos</small></div>
            ${filters(true)}
            <div class="chats" data-scroll="list">${visible.map(card).join('')||empty('Sin conversaciones con estos filtros.')}</div></section>`
    }
    function wa(txt){
        // Escapar el contenido antes de aplicar el formato de WhatsApp.
        return e(txt).replace(/(^|[\s(])\*([^*\n]+)\*/g,'$1<strong>$2</strong>').replace(/(^|[\s(])~([^~\n]+)~/g,'$1<s>$2</s>')
    }
    function bubble(m,idx){
        const bot=m.emisor.toLowerCase().startsWith('bot')
        const from=m.emisor==='cliente'?current.nombre:bot?(m.emisor.includes('recordatorio')?'Globix · recordatorio':'Globix'):m.emisor
        const src=detail.imagenes[m.flyer]
        return `<article class="message ${m.emisor!=='cliente'?'outgoing':''} ${bot?'bot':''}">
            <div class="message-label">${e(from)}</div>
            <div class="bubble">${m.flyer?`<strong>Flyer enviado · ${e(m.flyer)}</strong>${src?`<button class="flyer" data-act="flyer" data-value="${idx}"><img alt="${e(m.flyer)}" src="${src}"></button>`:'<br>'}`:''}${wa(m.texto)}${m.opciones.map(o=>`<div class="opcion">${e(o)}</div>`).join('')}</div>
            <div class="message-meta">${e(stamp(m.fecha))} ${ib('copiar','Copiar mensaje','copiar',idx)}</div></article>`
    }
    function history(){
        if (!detail||detail.id!==current?.id) return ''
        if (detail.error) return empty('No se pudo cargar el historial. Vuelve a actualizar.')
        return detail.historial.map((m,i)=>!s.search||norm(m.texto).includes(norm(s.search))?bubble(m,i):'').join('')||empty(s.search?'No hay mensajes que coincidan.':'Sin mensajes todavía.')
    }
    function conversation(c){
        if(!c||detail?.id!==c.id) return `<section class="conversation"><div class="empty">${icon('bandeja')}<h2>Selecciona una conversación</h2><p>Abre un contacto de la bandeja para revisar su caso.</p></div></section>`
        return `<section class="conversation"><div class="chat-view"><header class="chat-header">
          <span class="menu-movil">${ib('volver','Bandeja','atras')}</span>
          <span class="avatar">${initials(c.nombre)}</span><div class="contact"><strong>${e(c.nombre)}</strong><small>ID ${e(c.id)}</small></div>
          <span class="estado">${status(c)}</span>
          ${c.estado==='Cerrado'?button('estado','Reabrir','','primary','Listo para Asesor'):c.bot||c.asesor!==d.usuario?button('tomar','Atender yo','','primary'):button('estado','Devolver al bot','','','Atendido por Bot')}
          ${ib('lupa','Buscar en mensajes','buscar')}${ib('info','Caso y acciones','info')}${ib('acciones','Más acciones','more')}</header>
          ${s.lupa?`<input type="search" id="lupa" placeholder="Buscar en los mensajes" aria-label="Buscar en los mensajes" value="${e(s.search)}">`:''}
          <div class="messages" data-scroll="mensajes">${history()}</div>
          <form class="composer" id="escribir">
            <div class="composer-row"><textarea id="mensaje" rows="1" aria-label="Escribe un mensaje" placeholder="Escribe un mensaje…">${e(s.drafts.get(c.id)||'')}</textarea>
            ${ib('enviar','Enviar mensaje','send')}</div>
            <div class="composer-bottom">${d.prueba?'Envíos simulados · Sin conexión con WhatsApp':c.bot?'Al responder tomarás el chat y se pausará Globix.':'Enter para enviar · Mayús + Enter para saltar de línea'}</div>
          </form></div></section>`
    }


    function info(c){
        if (!c||!detail||!s.info) return ''
        const rev=detail.revision
        const ok=rev?.tipo==='cotizacion_validada'
        const stateOpts=[['Atendido por Bot','Globix'],['Listo para Asesor','Requiere asesor'],['Cerrado','Cerrado']]
        return `<aside class="details" data-scroll="details">
          <div class="details-title"><h2>Caso y acciones</h2>${ib('info','Cerrar ficha','cerrar')}</div>
          <div class="ficha">
            <div class="tipo">${e(c.servicio)}</div>
            <strong class="importe">${c.total?money(c.total):'Sin cotización'}</strong>
            <div class="fila">${status(c)}${alert(c)||e(c.motivo)}</div>
            <div class="avance">${d.pasos.map((paso,i)=>`<span title="${paso}" class="${i<detail.paso?'on':''}"></span>`).join('')}</div>
            <small>Paso ${detail.paso} de 5 · ${e(d.pasos[detail.paso-1])}</small>
          </div>
          ${detail.resumen?`<details data-item="resumen" open><summary>Resumen del caso</summary>
          <small>Derivado ${e(stamp(detail.derivado))}</small><p class="resumen">${wa(detail.resumen)}</p></details>`:''}
          <label>Asesor asignado${select('asignar','Asesor asignado',owners,c.asesor,'Sin asignar')}</label>
          <label>Estado del lead${select('estadoChat','Estado del lead',stateOpts,c.estado)}</label>
          <p class="meta">${e(detail.tipo)}<br>Último mensaje del cliente · ${elapsed(c)}<br>Primera atención útil · ${e(detail.primera)}</p>
          <div class="acciones">
          ${c.total?`<h3>Proforma</h3>
          ${rev?`<div class="revision">${ok?'Validada':'Corregida'} por ${e(rev.asesor)} · ${e(stamp(rev.timestamp))}${!ok?`<br>${e(d.categorias[rev.categoria])} ${e(rev.nota)}`:''}</div>`:''}
          ${button('validar',ok?'Reenviar PDF':'Validar y enviar PDF','send','solid')}
          ${button('descargar','Descargar proforma','descargar')}
          ${button('correccion','Corregir cotización','doc')}`:''}
          ${button('fallo','Reportar error de Globix','info')}${button('aviso','Enviar recordatorio','reloj')}
          ${c.estado!=='Cerrado'?button('estado','Finalizar conversación','fin','','Cerrado'):button('estado','Reabrir conversación','bandeja','','Listo para Asesor')}
          </div></aside>`
    }
    function quick(){
        const k=(id,label,num)=>button('kpi',label+' · '+num,'','contador',id)
        return `<div class="rapido">${k('total','Conversaciones',filtered.length)}
        ${k('derivados','Requieren asesor',filtered.filter(c=>has(c,'derivados')).length)}
        ${k('tarde','Esperan > 45 min',filtered.filter(c=>has(c,'tarde')).length)}
        ${k('cot','Cotizado',money(filtered.reduce((n,c)=>n+c.total,0)))}</div>`
    }
    function inbox(){
        return `${mobile&&current?'':quick()}<div class="inbox-layout ${current&&s.info?'details-open':''} ${current?'abierto':''}">${list()}${conversation(current)}${info(current)}</div>`
    }

    const palette=['#6d45c6','#f38a39','#db5166','#12a48c','#4178cf']
    const pct=(n,total)=>total?Math.round(100*n/total)+'%':'—'
    const dateText=day=>new Date(day+'T12:00:00Z').toLocaleDateString('es-PE',{day:'numeric',month:'short',timeZone:'UTC'}).replace('.','')
    const dot=(color)=>`<i class="punto" style="background:${color}"></i>`
    function biHeader(title,sub,action=''){
        return `<div class="bi-header"><div><h2>${e(title)}</h2><p>${e(sub)}</p></div>${action}</div>`
    }
    function seriesFor(rows){
        const cal=new Map()
        rows.forEach(c=>c.dias?.filter(inPeriod).forEach(day=>{
            if(!cal.has(day))cal.set(day,[])
            cal.get(day).push(c)
        }))
        const days=[...cal.keys()].sort()
        const end=f.periodo==='rango'&&f.hasta?f.hasta:d.hoy
        const start=f.periodo==='rango'?f.desde||days[0]||end:f.periodo?dateMinus(+f.periodo-1):days[0]||end
        const n=Math.min(31,Math.round((Date.parse(end)-Date.parse(start))/86400000)+1)
        return Array.from({length:Math.max(n,0)},(_,i)=>{
            const day=new Date(Date.parse(end)-(n-i-1)*86400000).toISOString().slice(0,10)
            return {day,items:cal.get(day)||[]}
        })
    }
    // Curvas cúbicas con puntos de control acotados: nunca superan el intervalo de los datos.
    function pathFor(points){
        return points.map(([x,y],i)=>{
            if(!i)return `M${x} ${y}`
            const [px,py]=points[i-1],dx=(x-px)*.36
            return `C${px+dx} ${py} ${x-dx} ${y} ${x} ${y}`
        }).join(' ')
    }
    function mini(arr,color,id){
        if(arr.length<2||Math.max(...arr)===0)return ''
        const pts=arr.slice(-15)
        const line=pathFor(pts.map((a,i)=>[i*88/(pts.length-1),31-a*26/Math.max(...pts)]))
        return `<svg viewBox="0 0 88 36" class="mini" aria-hidden="true"><defs><linearGradient id="fill${id}" x2="0" y2="1"><stop stop-color="${color}" stop-opacity=".25"/><stop offset="1" stop-color="${color}" stop-opacity=".01"/></linearGradient></defs>
          <path d="${line} L88 36 L0 36Z" fill="url(#fill${id})"/><path d="${line}" fill="none" stroke="${color}" stroke-width="2.1" stroke-linecap="round"/></svg>`
    }
    function trend(series){
        const title='Actividad de clientes'
        const top=biHeader(title,series.length?dateText(series[0].day)+' – '+dateText(series.at(-1).day)+' · '+series.length+' días':'Actividad del periodo',
            `<div class="legend">${dot(palette[0])}Conversaciones ${dot(palette[3])}Con cotización</div>`)
        if(!filtered.length||!series.some(p=>p.items.length))return top+empty('Sin actividad registrada en este intervalo.')
        const w=640,h=178, y0=12, max=Math.max(4,Math.ceil(Math.max(...series.map(p=>p.items.length))/4)*4)
        const x=i=>series.length===1?w/2:16+i*(w-32)/(series.length-1)
        const y=n=>y0+(h-y0)*(1-n/max)
        const step=Math.max(1,Math.ceil(series.length/(mobile?5:8)))
        const sets=[series.map(p=>p.items.length),series.map(p=>p.items.filter(c=>c.total>0).length)]
        const lines=sets.map((ns,j)=>{
            const color=palette[j===0?0:3]
            const line=pathFor(ns.map((n,i)=>[x(i),y(n)]))
            return `<defs><linearGradient id="area${j}" x2="0" y2="1"><stop stop-color="${color}" stop-opacity=".19"/><stop offset="1" stop-color="${color}" stop-opacity=".015"/></linearGradient></defs>
            <path d="${line} L${x(ns.length-1)} ${h} L${x(0)} ${h}Z" fill="url(#area${j})"/>
            <path d="${line}" stroke="${color}" stroke-width="2.8" vector-effect="non-scaling-stroke" fill="none" stroke-linecap="round"/>
            ${ns.map((n,i)=>`<circle cx="${x(i)}" cy="${y(n)}" r="${ns.length>20?2.4:3.8}" stroke="${color}" stroke-width="2" fill="white"/>`).join('')}`
        }).join('')
        return top+`<div class="trend">
        <svg aria-hidden="true" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none">${[0,1,2,3,4].map(n=>`<path d="M0 ${y(n*max/4)} H${w}" stroke="#e6e3ed" stroke-dasharray="4 4" fill="none"/>`).join('')}${lines}</svg>
        ${[0,1,2,3,4].map(n=>`<span class="tick" style="top:${y(n*max/4)/h*100}%">${n*max/4}</span>`).join('')}
        ${series.map(({day},i)=>{
            const label=dateText(day)
            return `<button type="button" class="slot ${i>series.length*.6?'right':''}" style="left:${x(i)/w*100}%;width:${Math.min(25,95/series.length)}%" data-act="dia" data-value="${day}" aria-label="${label}, ${sets[0][i]} conversaciones y ${sets[1][i]} con cotización">
            <span class="hint"><b>${label}</b> ${sets[0][i]} conversaciones<br>${sets[1][i]} con cotización</span></button>
            ${i%step===0&&i<=series.length-1||i===series.length-1&&i%step>=Math.ceil(step*.6)?`<span class="day" style="left:${x(i)/w*100}%">${label}</span>`:''}`
        }).join('')}</div>`
    }
    function ring(rows,center,title){
        const sum=rows.reduce((n,r)=>n+r[2],0)
        let offset=0
        const stroke=rows.map(([id,name,num,color])=>{
            if(!num||!sum)return ''
            const size=100*num/sum
            const gap=size===100?0:Math.min(.65,size*.1)
            const arc=`<circle class="ring-slice" r="48" cx="60" cy="60" pathLength="100" fill="none" stroke-width="15" stroke="${color}" stroke-dasharray="${size-gap} ${100-size+gap}" stroke-dashoffset="${-offset}" ${id?`data-act="grupo" data-value="${id}"`:''}><title>${e(name)} · ${num} (${pct(num,sum)})</title></circle>`
            offset+=size
            return arc
        }).join('')
        return `<div class="ring-wrap"><div class="ring">
          <svg viewBox="0 0 120 120" aria-label="${e(title)}"><circle r="48" cx="60" cy="60" stroke="#efecf4" stroke-width="15" fill="none"/>${stroke}</svg>
          <div><strong>${center}</strong><span>${title}</span></div></div>
          <div class="ring-key">${rows.map(([k,label,n,col])=>`<button ${k?'data-act="grupo" data-value="'+k+'"':'disabled'}>${dot(col)}<span>${e(label)}</span><b>${n}</b><small>${pct(n,sum)}</small></button>`).join('')}</div></div>`
    }
    function dashboard(){
        const series=seriesFor(filtered)
        const keys=['total','espera','sin','humano','cot']
        const symbols=['bandeja','reloj','info','asesor','doc']
        const count=k=>filtered.filter(c=>has(c,k)).length
        const missing=d.filas.filter(c=>!c.dias).length
        const kpis=keys.map((k,i)=>{
            const n=count(k)
            const sub=[filtered.filter(c=>c.estado!=='Cerrado').length+' activas',filtered.filter(c=>has(c,'espera')&&!c.asesor).length+' sin asignar',count('demora')+' con espera ≥ 15 min',filtered.length?pct(n,filtered.length)+' del total':'Sin conversaciones',money(filtered.reduce((sum,c)=>sum+c.total,0))][i]
            return `<button class="tile" style="--tint:${palette[i]}" data-act="kpi" data-value="${k}" title="Ver los chats de este indicador">
            <span class="tl"><i>${icon(symbols[i])}</i>${metrics[k]}</span><div class="num"><strong>${n}</strong>${mini(series.map(p=>p.items.filter(c=>has(c,k)).length),palette[i],i)}</div>
            <small>${e(sub)}</small></button>`
        }).join('')
        const states=[['bot','Globix',palette[0]],['humano','En atención',palette[3]],['espera','Pendientes',palette[1]],['cerrado','Cerrados','#a3afc6']].map(([id,l,col])=>[id,l,filtered.filter(c=>c.grupo===id&&c.dias).length,col])
        const advisors=[...owners,'-'].map(name=>{
            const cases=filtered.filter(c=>has(c,'derivados')&&(c.asesor||'-')===name)
            return {name,qty:cases.length,wait:cases.filter(c=>has(c,'espera')).length}
        }).filter(row=>row.qty).sort((a,b)=>b.qty-a.qty)
        const max=Math.max(...advisors.map(c=>c.qty),1)
        const priority=filtered.filter(c=>has(c,'espera')||has(c,'demora')||has(c,'compra')&&c.pendiente)
        priority.sort((a,b)=>Number(has(b,'compra'))-Number(has(a,'compra'))||Number(!!b.pendiente)-Number(!!a.pendiente)||(b.min||0)-(a.min||0))
        return `<div class="board" data-scroll="panel">
          <div class="toolbar-bi">${filters()}${button('tabla','Ver tabla','tabla','show-all')}</div>
          ${missing?`<div class="aviso">Faltan ${missing} historiales. Cifras parciales. ${button('actualizar','Consultar')}</div>`:''}
          <section class="tiles">${kpis}</section>
          <section class="bi-row">
           <div class="paper">${trend(series)}</div>
           <div class="paper">${biHeader('Estado de la atención','Distribución de las conversaciones')}${ring(states,filtered.length,'Chats')}</div>
          </section>
          <section class="bi-row bottom ${d.admin?'':'solo'}">
          ${d.admin?`<div class="paper load">${biHeader('Carga por asesor','Casos derivados sin cerrar')}
          <div class="legend">${dot(palette[3])}En atención ${dot(palette[1])}Pendientes</div><div class="team">
          ${advisors.map(({name,qty,wait})=>`<button class="team-row" data-act="owner" data-value="${e(name)}" title="${qty-wait} en atención · ${wait} pendientes">
             <span class="avatar">${name==='-'?'—':initials(name)}</span><b>${name==='-'?'Sin asignar':e(name)}</b>
             <span class="track"><i style="width:${100*(qty-wait)/max}%"></i><i style="width:${100*wait/max}%"></i></span><strong>${qty}</strong></button>`).join('')||empty('No hay casos derivados.')}</div></div>`:''}
          <div class="paper urgent">
          ${biHeader('Atención prioritaria','Primero las compras pendientes, luego las mayores esperas',button('kpi','Ver '+priority.length+' casos','arrow','go-cases','prioridad'))}
          <div class="urgent-row labels"><span>Cliente</span><span>Motivo</span><span>Asesor</span><span>Espera</span></div>
          ${priority.slice(0,5).map(c=>`<button class="urgent-row" data-act="abrir" data-value="${e(c.id)}"><b><i class="sign"></i>${e(c.nombre)}</b>
            <span>${alert(c)||`<span class="reason">${e(c.motivo||'Sin respuesta')}</span>`}</span><span>${e(c.asesor||'Sin asignar')}</span>
            <span class="${c.min>45?'red':''}" title="Desde el último mensaje del cliente">${elapsed(c)}</span>${icon('arrow')}</button>`).join('')||empty('Todo al día. No hay casos prioritarios.')}
          </div></section>
          <div class="foot">Se cuenta cada chat una vez en el periodo. Las curvas muestran los días con mensajes del cliente y el estado actual de esos chats. Los importes son cotizaciones registradas.</div>
        </div>`
    }

    function performanceView(){
        const m=d.indicadores||{}
        const r=m.resumen||{},k=m.kpi||{},ef=m.estricto||{}, rev=m.revisiones||{}
        const refs={bot:k.por_actor?.bot?.atendidos||0,asesor:k.por_actor?.asesor?.atendidos||0}
        const hours=[['1','1 hora'],['24','24 horas'],['168','7 días'],['0','Historial']]
        const tab=`<div class="toolbar-bi">
            <div class="segment">${hours.map(([key,label])=>button('periodo_m',label,'',String(d.horas)===key?'elegida':'',key)).join('')}</div>
            ${button('avanzado','Informe técnico','doc','show-all')}</div>`
        const sec=ms=>ms==null?'—':(ms/1000).toFixed(1)+' s'
        const usd=(n,places=4)=>n==null?'—':'USD '+Number(n).toFixed(places)
        const pc=n=>n==null?'—':Math.round(n*100)+'%'
        const int95=o=>o.ic95?'IC 95 % · '+o.ic95.map(pc).join(' – '):'Sin intervalo'
        const card=(label,value,sub,i,ic)=>`<div class="tile" style="--tint:${palette[i]}">
            <span class="tl"><i>${icon(ic)}</i>${label}</span><div class="num"><strong>${value}</strong></div><small>${sub}</small></div>`
        const value=(l,v)=>`<div class="level"><span>${e(l)}</span><strong>${e(v)}</strong></div>`
        function ranking(obj){
            const list=Object.entries(obj||{}).sort((a,b)=>b[1]-a[1])
            const max=Math.max(...list.map(row=>row[1]),1)
            return list.map(([name,n],i)=>`<div class="rank"><span title="${e(name)}">${e(name)}</span>
               <div class="track"><i style="width:${100*n/max}%;background:${palette[i%5]}"></i></div><b>${n}</b></div>`).join('')
        }
        const share=k.porcentaje||0
        const recent=m.ultimos||[]
        if (!m.kpi)return `<div class="board">${tab}${empty('No se pudieron consultar las métricas. Actualiza para volver a intentarlo.')}</div>`
        return `<div class="board stats" data-scroll="metricas">
          ${tab}
          <div class="tiles">
            ${card('Chats con turnos',r.conversaciones||0,(r.turnos||0)+' turnos registrados',0,'bandeja')}
            ${card('Atención útil', k.minutos_p50!=null?Number(k.minutos_p50.toFixed(1))+' min':'—','Mediana de primera atención',1,'reloj')}
            ${card('Sin atención útil',k.sin_atencion_util??'—',(k.en_curso||0)+' dentro del plazo',2,'info')}
            ${card('Respuesta al cliente',sec(r.latencia_total_cliente?.p50_ms),'p95 · '+sec(r.latencia_total_cliente?.p95_ms),3,'metricas')}
            ${card('Costo por chat',usd(r.costo_por_conversacion_usd),usd(r.costo_por_1000_conversaciones_usd,2)+' por mil chats',4,'doc')}
          </div>
          <div class="bi-row bottom">
            <section class="paper">
              ${biHeader('Primera atención útil','Porcentaje atendido en '+(k.plazo_min||60)+' minutos o menos')}
              <div class="quality">
                <div class="gauge"><svg viewBox="0 0 128 87">
                  <path d="M10 69 A54 54 0 0 1 118 69" fill="none" stroke="#efedf6" stroke-width="12" stroke-linecap="round"/>
                  <path d="M10 69 A54 54 0 0 1 118 69" fill="none" stroke="${share>=.8?palette[3]:palette[0]}" stroke-width="${share?12:0}" stroke-linecap="round" pathLength="100" stroke-dasharray="${share*100} 100"/>
                </svg><b>${pc(k.porcentaje)}</b><span>${k.a_tiempo||0} de ${k.leads_evaluables||0} a tiempo</span></div>
                <div class="detail-kpi">${value('Globix',refs.bot)}${value('Asesores',refs.asesor)}${value('Resolutiva',pc(ef.porcentaje))}</div>
              </div>
              <div class="foot">${int95(k)} · Atención resolutiva ${int95(ef)}</div>
            </section>
            <section class="paper response-types">
            ${biHeader('Respuestas de Globix','Turnos por tipo de respuesta')}
            ${ranking(r.tipos_respuesta)||empty('No se registraron turnos en este periodo.')}</section>
          </div>
          <div class="bi-row">
            <section class="paper">${biHeader('Control de calidad','Validaciones de cotizaciones y errores reportados por el equipo')}
             <div class="quality-cards">${value('Revisadas',rev.cotizaciones_revisadas||0)}${value('Validadas',rev.cotizaciones_validadas||0)}${value('Errores reportados',rev.errores_reportados||0)}</div>
             ${rev.cotizaciones_revisadas?`<p class="meta">${pc(rev.porcentaje_validadas)} validadas sin corrección · ${int95(rev)}</p>`:''}
             ${ranking(Object.fromEntries(Object.entries(rev.errores_por_categoria||{}).map(([id,n])=>[d.categorias[id]||id,n])))||'<p class="meta">No hay errores reportados en el periodo.</p>'}
            </section>
            <section class="paper">${biHeader('Uso del modelo','Costos y rendimiento del servicio de IA')}
              ${value('Latencia p50 / p95',sec(r.latencia_llm?.p50_ms)+' / '+sec(r.latencia_llm?.p95_ms))}
              ${value('Tokens por turno · entrada / salida',Math.round(r.tokens_entrada_promedio||0)+' / '+Math.round(r.tokens_salida_promedio||0))}
              ${value('Costo del periodo',usd(r.costo_total_usd))}
              ${r.precio_usd_por_millon?`<p class="meta">Por millón de tokens · ${usd(r.precio_usd_por_millon.entrada,2)} de entrada y ${usd(r.precio_usd_por_millon.salida,2)} de salida.</p>`:''}
            </section>
          </div>
          <section class="paper turns">
            ${biHeader('Últimos turnos','Los identificadores se sustituyen por números locales a esta consulta.',button('avanzado','Administración','ajuste','go-cases'))}
            <div class="recientes"><table><thead><tr>${['Hora','Chat','Respuesta','Llamadas','Espera','Entrada','Salida','Costo'].map(l=>`<th>${l}</th>`).join('')}</tr></thead><tbody>
            ${recent.map(r=>`<tr><td>${e(stamp(r.timestamp))}</td><td>${r.chat}</td><td>${e(r.tipo)}</td><td>${r.llamadas_llm}</td><td>${sec(r.latencia_total_ms)}</td><td>${r.tokens_entrada}</td><td>${r.tokens_salida}</td><td>${usd(r.costo_usd,5)}</td></tr>`).join('')}</tbody></table></div>
          </section>
        </div>`
    }


    function table(){
        const n=visible.length
        const columns=[['nombre','Contacto'],['estado','Estado'],['asesor','Asesor'],['servicio','Servicio'],['total','Cotización'],['hora','Último mensaje']]
        const sortHead = ([key,label])=>{
            const on=s.sort===key
            return `<th aria-sort="${on?(s.desc?'descending':'ascending'):'none'}"><button data-act="sort" data-value="${key}">${label} <span>${on?(s.desc?'↓':'↑'):'↕'}</span></button></th>`
        }
        let rows=[...visible]
        if(s.sort)rows.sort((a,b)=>{
            const val=c=>s.sort==='estado'?groups[c.grupo]:c[s.sort]
            return (s.desc?-1:1)*(s.sort==='total'?val(a)-val(b):String(val(a)).localeCompare(String(val(b)),'es'))
        })
        const pages=Math.max(1,Math.ceil(n/20))
        s.page=Math.max(1,Math.min(pages,s.page||1))
        const range=(s.page-1)*20
        rows=rows.slice(range,range+20)
        const moneyText=money(visible.reduce((sum,c)=>sum+c.total,0))
        return `${filters()}<section class="dataset">
           <div class="list-heading"><strong>${n} conversaciones</strong><span>${moneyText==='—'?'Sin cotizaciones':moneyText+' cotizados'}</span></div>
           <div class="dashboard" data-scroll="tabla">
           <table><thead><tr>${columns.map(sortHead).join('')}<th></th></tr></thead>
           <tbody>${rows.map(c=>`<tr data-act="abrir" data-value="${e(c.id)}">
           <td><div class="identidad"><i class="avatar">${initials(c.nombre)}</i><button data-act="abrir" class="enlace" data-value="${e(c.id)}">${e(c.nombre)}</button></div></td>
           <td>${status(c)}${has(c,'compra')?'<small> · Quiere comprar</small>':''}</td><td>${e(c.asesor||'Sin asignar')}</td>
           <td>${e(c.servicio)}</td><td>${money(c.total)}</td><td>${e(stamp(c.hora))}</td><td>${icon('arrow')}</td></tr>`).join('')}</tbody></table>
           ${n?'':empty('No hay chats con esos filtros.')}</div>
           <footer><span>${n?range+1:0}–${range+rows.length} de ${n}</span><div>
           <button type="button" data-act="prev" ${s.page===1?'disabled':''}>Anterior</button>
           <b>${s.page} / ${pages}</b><button type="button" data-act="next" ${s.page===pages?'disabled':''}>Siguiente</button></div></footer>
           </section>`
    }
    function popup(){
        if(!s.modal) return ''
        const c=current
        const tipo=s.modal
        const form=tipo==='correccion'||tipo==='fallo'
        let title='', content=''
        if(tipo==='ajustes'){
            title='Preferencias'
            content=`<label class="check"><input type="checkbox" id="auto" ${d.auto?'checked':''}> Actualizar automáticamente</label>
            <p>Mensajes cada 5 segundos y bandeja cada 15 segundos.</p>
            <label class="check"><input type="checkbox" id="movil" ${d.movil?'checked':''}> Vista para celular</label>`
        }else if(!c){return ''}
        else if(tipo==='acciones'){
            title='Acciones del caso'
            content=`<div class="acciones">${button('info','Caso y acciones','info')}
              ${!c.bot?button('estado','Devolver al bot','bandeja','','Atendido por Bot'):''}
              ${c.estado!=='Cerrado'?button('estado','Finalizar conversación','fin','','Cerrado'):''}
              ${button('aviso','Enviar recordatorio','reloj')}${button('fallo','Reportar error de Globix','info')}</div>`
        }else if(form){
            title=tipo==='fallo'?'Reportar error de Globix':'Corregir cotización'
            const bots=detail.historial.filter(m=>m.emisor.toLowerCase().startsWith('bot')).slice(-15).reverse()
            let puede=tipo!=='fallo'||bots.length
            content=`<p>La revisión es interna. El cliente no recibirá este registro.</p>
            ${tipo==='fallo'?bots.length?`<label>Mensaje de Globix${select('problema','Mensaje de Globix',bots.map(m=>[String(m.id),time(m.fecha)+' · '+m.texto.slice(0,75)]),s.msg)}</label>`:empty('Todavía no hay mensajes de Globix.'):''}
            ${puede?`<label>¿Qué estuvo mal?${select('categoria','Categoría',Object.entries(d.categorias),s.cat,'Elige una opción')}</label>
             <label>Nota interna (opcional)<textarea maxlength="500" id="nota" rows="3">${e(s.nota)}</textarea></label>
             ${button('guardar','Guardar revisión','fin','solid')}`:''}`
        }else if(tipo==='flyer'){
            title='Flyer enviado'
            content=`<img class="ampliado" src="${detail.imagenes[s.flyer]}" alt="${e(s.flyer)}">`
        }else{
            const envios={validar:['Validar y enviar PDF','Enviar proforma formal a','pdf'],aviso:['Enviar recordatorio','Enviar recordatorio a','recordatorio'],tomar:['Atender yo','Tomar el caso de','tomar']}
            const [label,info,accion]=envios[tipo]
            title=label
            content=`<p>${info} <strong>${e(c.nombre)}</strong>${tipo==='validar'?' · '+money(c.total):''}.</p>
            <p>${tipo==='tomar'?'El caso pasará a tu nombre y Globix quedará en pausa.':d.prueba?'Envío simulado en este equipo.':'El mensaje se enviará por WhatsApp.'}</p>
            <div class="fila">${button('cancelar','Cancelar')}${button('confirmar',label,'fin','solid',accion)}</div>`
        }
        return `<div class="overlay"><section role="dialog" aria-modal="true" aria-label="${title}" class="dialog">
          <div class="details-title"><h2>${title}</h2>${ib('cancelar','Cerrar','cerrar')}</div>${content}</section></div>`
    }


    function notify(message,error=false){
        const n=$('#feedback')
        if(!n) return
        n.textContent=message
        n.hidden=false
        n.classList.toggle('error',error)
        clearTimeout(s.hide)
        s.hide=setTimeout(()=>{n.hidden=true},error?7000:3200)
    }
    function draw(){
        const before=root.getRootNode().activeElement
        const focus=before?.id
        const caret=before?.selectionStart
        const scroll={}
        root.querySelectorAll('[data-scroll]').forEach(el=>scroll[el.dataset.scroll]=[el.scrollTop,el.scrollHeight-el.clientHeight-el.scrollTop])
        const closed=[...root.querySelectorAll('details:not([open])')].map(node=>node.dataset.item)
        const different=s.lastSelected!==d.seleccion
        s.lastSelected=d.seleccion
        if(different){s.lupa=false;s.search='';s.modal=''}
        root.innerHTML=`<div class="workspace ${mobile?'compact':''} ${s.menu?'show-nav':''}">
          ${sidebar()}${s.menu?'<div class="veil" data-act="menu"></div>':''}
          <main class="main">${bar()}
          ${d.error?'<div role="alert" class="aviso">No se pudo actualizar la bandeja. Los datos pueden estar desactualizados.</div>':''}
          ${active==='metricas'?performanceView():active==='panel'?dashboard():active==='tabla'?table():inbox()}
          </main>${popup()}<div id="feedback" role="status" hidden></div></div>`
        Object.entries(scroll).forEach(([key,[y,delta]])=>{
            const el=$(`[data-scroll="${key}"]`)
            if(el && (!different||!['mensajes','details'].includes(key)))el.scrollTop=y
        })
        if(!different)closed.forEach(id=>{ const el=$(`[data-item="${id}"]`);if(el)el.open=false })
        const messages=$('.messages')
        if(messages&&(different||!scroll.mensajes||scroll.mensajes[1]<50||s.bottom)) messages.scrollTop=messages.scrollHeight
        s.bottom=false
        if(focus&&!different){
            const field=$('#'+CSS.escape(focus))
            field?.focus({preventScroll:true})
            if(caret!=null) field?.setSelectionRange?.(caret,caret)
        }
        if(s.pending) root.setAttribute('aria-busy','true')
        else root.removeAttribute('aria-busy')
        if(s.modal&&!$('section[role=dialog]')?.contains(root.getRootNode().activeElement)) $('section[role=dialog] button')?.focus()
    }
    function emit(accion,valor='',extra={}){
        if(s.pending)return
        const uid=crypto.randomUUID()
        s.pending={uid,accion,valor,id:d.seleccion}
        root.setAttribute('aria-busy','true')
        setTriggerValue('evento',{...s.pending,...extra})
        clearTimeout(s.timeout)
        s.timeout=setTimeout(()=>{
            if(s.pending?.uid===uid){
                s.pending=null
                root.removeAttribute('aria-busy')
                notify('La operación sigue sin confirmar. Actualiza antes de repetirla.',true)
            }
        },48000)
    }
    function navigate(target){
        s.menu=false;s.modal=''
        if(target!=='tabla')s.kpi=''
        if(target==='bandeja'&&mobile)s.abiertoMovil=false
        if(target===active) draw()
        else emit(target)
    }
    function reply(){
        const v=$('#mensaje')?.value.trim()
        if(v&&current)emit('mensaje',v)
    }
    function localChange(){
        // Los filtros son locales. Su edición no provoca llamadas de escritura.
        componentUpdate()
    }
    function click(event){
        const target=event.target.closest('[data-act]')
        if(!target||s.pending)return
        const {act:a,value:v}=target.dataset
        if(a==="periodo_m"||a==="avanzado"){emit(a,v);return}
        if(a in sections){navigate(a);return}
        if(a==='periodoOff'){f.periodo=f.desde=f.hasta='';localChange();return}
        if(a==='sort'||a==='next'||a==='prev'){
            if(a==='sort'){
                s.desc=s.sort===v?!s.desc:['hora','total'].includes(v)
                s.sort=v;s.page=1
            }else s.page+=a==='next'?1:-1
            draw();$('.dashboard').scrollTop=0;return
        }
        if(a==='volver')s.abiertoMovil=false
        if(a==='salir'||a==='actualizar'||a==='volver'){emit(a);return}
        if(a==='abrir'){s.abiertoMovil=true;s.modal='';emit('abrir','',{id:v});return}
        if(a==='kpi'){s.page=1;s.kpi=v==='total'?'':v;navigate('tabla');return}
        if(a==='grupo'||a==='owner'||a==='dia'){
            if(a==='dia'){f.periodo='rango';f.desde=f.hasta=v}
            else { const k=a==='grupo'?'estado':'asesor';f[k]=f[k]===v?'':v }
            if(a==='dia')navigate('tabla');else localChange();return
        }
        if(a==='limpiar'||a==='quitar'){
            if(a==='limpiar')Object.keys(f).forEach(k=>f[k]='')
            s.kpi='';localChange();return
        }
        if(a==='menu')s.menu=!s.menu
        if(a==='lupa'){s.lupa=!s.lupa;s.search=''}
        if(a==='info'){s.info=s.modal==='acciones'||!s.info;s.modal=''}
        if(a==='cancelar')s.modal=''
        if(a==='copiar'){
            navigator.clipboard.writeText(detail.historial[+v].texto).then(()=>notify('Mensaje copiado')).catch(()=>notify('Selecciona el texto para copiarlo.',true))
            return
        }
        if(a==='enviar'){reply();return}
        if(a==='estado'||a==='descargar'){emit(a,v);return}
        if(['acciones','ajustes','aviso','validar','correccion','fallo','tomar','flyer'].includes(a)){
            s.menu=false;s.modal=a;s.nota=s.cat=s.msg=''
            if(a==='flyer')s.flyer=detail.historial[+v].flyer
        }
        if(a==='confirmar'){emit(v);return}
        if(a==='guardar'){
            if(!s.cat){notify('Elige una categoría de revisión.',true);return}
            emit(s.modal==='correccion'?'corregir':'reportar',s.cat,{nota:s.nota,mensaje:Number($('#sel-problema')?.value||0)})
            return
        }
        draw()
        if(a==='lupa')$('#lupa')?.focus()
    }
    function change({target:t}){
        const k=t.dataset.key
        if(t.id==='auto'||t.id==='movil'){emit(t.id,t.checked);return}
        if(k==='asignar'&&t.value){emit('asignar',t.value);return}
        if(k==='estadoChat'){emit('estado',t.value);return}
        if(k==='categoria'){s.cat=t.value;return}
        if(k==='problema'){s.msg=t.value;return}
        if(k==='orden')s.order=t.value
        if(k==='graph')s.graph=t.value
        if(k in f) {f[k]=t.value;s.page=1}
        if(k==='orden') {s.sort='';s.page=1}
        if(k&&k!=='q')localChange()
    }
    function input({target:t}){
        if(t.id==='mensaje'){
            s.drafts.set(d.seleccion,t.value)
            t.style.height='auto';t.style.height=Math.min(t.scrollHeight+2,128)+'px'
        }else if(t.id==='lupa'){s.search=t.value;$('.messages').innerHTML=history()}
        else if(t.id==='nota')s.nota=t.value
        else if(t.id==='buscar'&&!t.composing){f.q=t.value;s.page=1;localChange()}
    }
    function keys(event){
        if(event.key==='Escape'){
            s.modal='';s.menu=false;s.search='';s.lupa=false;draw()
        }
        if(event.key==='Enter'&&!event.shiftKey&&!event.isComposing&&event.target.id==='mensaje'){
            event.preventDefault();reply()
        }
        if(event.key==='Tab'&&s.modal){
            const els=[...root.querySelectorAll('[role=dialog] :is(button,input,select,textarea)')]
            const index=els.indexOf(event.target)
            if(index===0&&event.shiftKey||index===els.length-1&&!event.shiftKey){
                event.preventDefault();els[event.shiftKey?els.length-1:0]?.focus()
            }
        }
    }
    function componentUpdate(){
        // Vuelve a evaluar las filas y los filtros locales sin perder el foco.
        s.force=true
        consola({parentElement,data:d,setTriggerValue})
    }
    const result=d.resultado
    const ack=result&&result.uid===s.pending?.uid
    if(ack){
        clearTimeout(s.timeout)
        if(!result.error){
            if(result.accion==='mensaje'&&s.drafts.get(s.pending.id)?.trim()===s.pending.valor){
                s.drafts.delete(s.pending.id);s.bottom=true
            }
            if(result.accion==='movil'||result.accion==='volver')s.info=false
            if(!['auto','movil'].includes(result.accion))s.modal=''
            if(result.pdf){
                const url=URL.createObjectURL(new Blob([Uint8Array.from(atob(result.pdf),c=>c.charCodeAt(0))],{type:'application/pdf'}))
                const a=document.createElement('a')
                a.download='Proforma_Globex.pdf';a.href=url;a.click()
                setTimeout(()=>URL.revokeObjectURL(url),30000)
            }
        }
        s.pending=null
    }
    if(!s.observer){
        const obs = new ResizeObserver(()=>{
            if (!root.isConnected) {obs.disconnect();return}
            if((innerWidth<790||s.movilForzado)!==s.compact) s.redraw()
        })
        obs.observe(root);s.observer=obs
    }
    s.movilForzado=d.movil;s.redraw=componentUpdate
    root.onclick=click;root.oninput=input;root.onchange=change;root.onkeydown=keys
    root.onsubmit=event=>{event.preventDefault();reply()}
    const signature=JSON.stringify([d.seleccion,d.vista,d.auto,d.movil,d.error,d.filas,d.detalle?.historial,d.detalle?.revision,d.detalle?.resumen,d.detalle?.error,d.indicadores,d.horas])
    if(s.compact!==mobile){s.force=true;s.compact=mobile}
    if(!root.firstElementChild||s.force||ack||s.signature!==signature){
        s.force=false;s.signature=signature
        draw()
    }else if($('.sync'))$('.sync').textContent=d.actualizado+' · Lima'
    if(ack&&(result.error||result.aviso))notify(result.error||result.aviso,!!result.error)
}