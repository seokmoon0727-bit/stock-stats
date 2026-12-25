'use strict';
/* 나만의 주식 통계 — one page for computer and phone. Data comes from data/*.json, built by GitHub Actions.
   Holdings are kept only in this browser (localStorage), never sent anywhere. */

const NAV = [
  ['home', '홈', '⌂'], ['momentum', '모멘텀', '↗'], ['ai', 'AI 예측', '◎'], ['value', '엔비디아형', '◆'], ['sim', '시뮬레이션', '₩'], ['stats', '통계', '▤']
];
const S = { daily: null, live: null, pred: null, closes: null, sim: null, byT: {}, predT: {}, sort: { key: 'rank', dir: 1 }, momN: 20, q: '' };

/* ---------- storage (browser only) ---------- */
function loadHold() {
  try { const v = JSON.parse(localStorage.getItem('ss_holdings') || 'null'); if (v && Array.isArray(v.tickers)) return v; } catch (e) {}
  return { tickers: [], plan: '' };
}
function saveHold(v) { try { localStorage.setItem('ss_holdings', JSON.stringify(v)); } catch (e) {} }

/* ---------- formatting ---------- */
const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const pct = (x, d = 1) => (x == null || isNaN(x) ? '–' : (x >= 0 ? '+' : '') + (x * 100).toFixed(d) + '%');
const pc0 = (x) => (x == null || isNaN(x) ? '–' : Math.round(x * 100) + '%');
const cls = (x) => (x == null || isNaN(x) || x === 0 ? '' : x > 0 ? 'up' : 'down');
const sp = (x, d) => `<span class="num ${cls(x)}">${pct(x, d)}</span>`;
function won(v) {
  if (v >= 1e8) return (v / 1e8).toFixed(2) + '억 원';
  if (v >= 1e6) return Math.round(v / 1e4).toLocaleString('ko-KR') + '만 원';
  return Math.round(v).toLocaleString('ko-KR') + '원';
}
const ko = (t, en) => (S.ko && S.ko[t]) || en || t;
const isDesk = () => matchMedia('(min-width: 960px)').matches;

/* ---------- data ---------- */
async function getJSON(p) {
  try { const r = await fetch(p + '?t=' + Date.now(), { cache: 'no-store' }); if (!r.ok) return null; return await r.json(); } catch (e) { return null; }
}
async function load() {
  const [d, l, p, s, k, s100, rot, paper, opt, vs, ag, kn] = await Promise.all([getJSON('data/daily.json'), getJSON('data/live.json'), getJSON('data/predict.json'), getJSON('data/sim.json'), S.ko ? S.ko : getJSON('data/ko_names.json'), getJSON('data/sim100.json'), S.rot ? S.rot : getJSON('data/rotate_grid.json'), getJSON('data/paper.json'), S.opt ? S.opt : getJSON('data/optimize.json'), getJSON('data/value_screen.json'), getJSON('data/agent.json'), getJSON('data/knowledge.json')]);
  S.paper = paper; S.opt = opt; S.vs = vs; S.agent = ag; S.kn = kn;
  S.s100 = s100; S.rot = rot;
  S.ko = k || {};
  S.daily = d; S.live = l; S.pred = p; S.sim = s; S.byT = {}; S.predT = {};
  if (d) for (const row of d.stocks) { const o = {}; d.cols.forEach((c, i) => (o[c] = row[i])); S.byT[o.ticker] = o; }
  if (p) for (const r of p.stocks) S.predT[r[0]] = { p20: r[3], p60: r[4] };
  const live = liveOn();
  const asof = live ? `실시간(16분 지연) ${S.live.asof}` : d ? `${d.date} 미국장 종가 기준` : '데이터 없음';
  document.getElementById('asof').textContent = asof;
  document.getElementById('side-asof').textContent = asof;
}
function liveOn() { return !!(S.live && S.daily && S.live.day > S.daily.date); }
function todayChg(t) {
  if (liveOn() && S.live.chg[t] != null) return S.live.chg[t];
  const o = S.byT[t]; return o ? o.r1d : null;
}
async function closes() { if (!S.closes) S.closes = await getJSON('data/closes.json'); return S.closes; }

/* ---------- charts ---------- */
function lineChart(series, o = {}) {
  const W = o.w || 640, H = o.h || 200, P = 4;
  const all = series.flatMap((s) => s.v.filter((x) => x != null));
  if (!all.length) return '<div class="empty">차트 데이터 없음</div>';
  let lo = Math.min(...all), hi = Math.max(...all);
  if (o.base != null) { lo = Math.min(lo, o.base); hi = Math.max(hi, o.base); }
  const pad = (hi - lo) * 0.06 || 1; lo -= pad; hi += pad;
  const n = Math.max(...series.map((s) => s.v.length));
  const X = (i) => (P + (i * (W - 2 * P)) / Math.max(n - 1, 1)).toFixed(1);
  const Y = (v) => (P + (1 - (v - lo) / (hi - lo)) * (H - 2 * P)).toFixed(1);
  let g = '';
  if (o.base != null) g += `<line x1="0" x2="${W}" y1="${Y(o.base)}" y2="${Y(o.base)}" stroke="#C6C6C8" stroke-dasharray="4 4"/>`;
  for (const s of series) {
    const pts = s.v.map((v, i) => (v == null ? null : X(i) + ',' + Y(v))).filter(Boolean).join(' ');
    if (s.fill) g += `<polygon points="${X(0)},${H} ${pts} ${X(s.v.length - 1)},${H}" fill="${s.color}" opacity=".08"/>`;
    g += `<polyline points="${pts}" fill="none" stroke="${s.color}" stroke-width="${s.w || 2}" stroke-linejoin="round" stroke-linecap="round" ${s.dash ? 'stroke-dasharray="5 4"' : ''}/>`;
  }
  return `<svg class="chart" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" style="aspect-ratio:${W}/${H}">${g}</svg>`;
}
const legend = (items) => `<div class="legend">${items.map(([c, t]) => `<span><i style="background:${c}"></i>${esc(t)}</span>`).join('')}</div>`;

/* ---------- views ---------- */
function flagPill(f) {
  if (!f) return '';
  return `<span class="pill ${f.startsWith('제외') ? 'warn' : 'hot'}">${esc(f.startsWith('제외') ? '폭락 표시' : '최근 급등')}</span>`;
}
function stockRow(o, rk, right) {
  return `<div class="row" data-t="${esc(o.ticker)}"><div class="rk">${rk}</div>
    <div class="nm"><b>${esc(ko(o.ticker, o.name))}</b> ${flagPill(o.flag)}<small>${esc(o.ticker)} · ${esc(o.sector)}</small></div>
    <div class="rt">${right}</div></div>`;
}

function vHome() {
  const d = S.daily; if (!d) return noData();
  const H = loadHold(); const live = liveOn();
  const spyC = live ? S.live.spy.chg : d.spy.r1d;
  const up = live ? S.live.up_ratio : null;
  // holdings
  let hh = `<section class="card c6"><h2>지금 내 5종목 현황 <small>${live ? '오늘 장중' : esc(d.date) + ' 종가'} · <a href="#" data-act="settings">편집</a></small></h2>`;
  if (!H.tickers.length) hh += `<div class="empty">보유 종목을 아직 넣지 않았어요.<br><button class="btn ghost" data-act="settings" style="margin-top:10px">종목 넣기</button><br><small>이 브라우저에만 저장돼요.</small></div>`;
  else {
    hh += `<div class="rows">` + H.tickers.map((t) => {
      const o = S.byT[t] || { ticker: t, name: '', sector: '' }; const p = S.predT[t];
      return `<div class="hold" data-t="${esc(t)}"><div><b>${esc(ko(t, o.name))}</b> <small class="mute">${esc(t)}</small></div>
        <div class="num" style="text-align:right">${sp(todayChg(t))}</div>
        <div class="meta"><span class="pill">순위 ${o.rank ? Math.round(o.rank) : '–'}</span><span class="pill">고점 대비 ${pct(o.off_high)}</span>
        ${p ? `<span class="pill">AI 60일 SPY 이길 확률 ${pc0(p.p60)}</span>` : ''}${flagPill(o.flag)}
        <span class="pill">${esc(o.news_today || '')}</span></div></div>`;
    }).join('') + `</div>`;
  }
  hh += `</section>`;
  // current momentum top 5 by the rule
  const ranked = Object.values(S.byT).filter((o) => o.rank).sort((a, b) => a.rank - b.rank);
  const okr = ranked.filter((o) => !(o.flag || '').startsWith('제외'));
  const five = okr.slice(0, 5), wait = okr.slice(5, 10), held = new Set(H.tickers);
  const tt = `<section class="card c6"><h2>현재 모멘텀 상위 5 추천 <small>규칙 기준 · ${esc(d.date)} 종가</small></h2><div class="rows">` +
    five.map((o) => `<div class="hold" data-t="${esc(o.ticker)}"><div><b>${Math.round(o.rank)}. ${esc(ko(o.ticker, o.name))}</b> <small class="mute">${esc(o.ticker)} · ${esc(o.sector)}</small></div>
      <div class="num" style="text-align:right">${sp(o.r6m)}<small class="mute" style="display:block;font-size:11.5px">6개월</small></div>
      <div class="meta"><span class="pill">12개월 ${pct(o.r12m_skip1m)}</span><span class="pill">고점 대비 ${pct(o.off_high)}</span><span class="pill">AI 60일 ${pc0((S.predT[o.ticker] || {}).p60)}</span>
      ${held.size ? (held.has(o.ticker) ? '<span class="pill hot">보유 중</span>' : '<span class="pill warn">미보유</span>') : ''}</div></div>`).join('') +
    `</div><p class="note">대기: ${wait.map((o) => esc(ko(o.ticker, o.name))).join(' → ')}</p>
    <p class="note">폭락 표시 종목은 빼고 뽑아요. 순위는 매일 바뀌고, 규칙상 이 목록으로 맞추는 건 3개월마다예요(다음: 2027년 3월 초).</p></section>`;
  let h = hh + tt + `<section class="card c8"><h2>시장 <small>${live ? '오늘 장중' : '직전 거래일'}</small></h2><div class="kpis">
    <div class="kpi"><div class="l">SPY</div><div class="v">${sp(spyC)}</div><div class="s">5일 ${pct(d.spy.r5d)}</div></div>
    <div class="kpi"><div class="l">고점 대비</div><div class="v num">${pct(d.spy.off_high)}</div><div class="s">52주 최고가 기준</div></div>
    <div class="kpi"><div class="l">${live ? '오른 종목 비율' : '50일선 위 종목'}</div><div class="v num">${pc0(live ? up : d.breadth)}</div><div class="s">${live ? 'S&P 500 안에서' : '15% 아래면 시장 전체 폭락 신호'}</div></div>
    <div class="kpi"><div class="l">QQQ</div><div class="v">${sp(live ? S.live.qqq : d.qqq_r1d)}</div><div class="s">${live ? '오늘' : '직전 거래일'}</div></div></div>`;
  if (live && S.live.spy.line.length > 2) {
    h += `<div style="margin-top:14px">${lineChart([{ v: S.live.spy.line.map((x) => x[1]), color: spyC >= 0 ? '#D92D20' : '#1D4ED8', fill: true }], { h: 150, base: S.live.spy.prev })}</div>
      <p class="note">SPY 오늘 흐름 (${esc(S.live.spy.line[0][0])}–${esc(S.live.spy.line[S.live.spy.line.length - 1][0])} ET, 점선 = 어제 종가)</p>`;
  }
  h += `</section>`;
  // alerts
  const myAlerts = H.tickers.filter((t) => S.byT[t] && (S.byT[t].flag || '').startsWith('제외'));
  h += `<section class="card c4"><h2>알림</h2>${myAlerts.length
    ? `<div class="banner">${myAlerts.map(esc).join(', ')}: 최근 고점에서 5일 안에 20% 넘게 빠졌어요. 규칙상 그 요일 모으기를 대기 1순위로 바꾸는 신호예요.</div>`
    : `<div class="banner ok">내 보유 종목에 폭락 표시가 없어요. 규칙상 할 일 없음.</div>`}
    <p class="note">모멘텀 상위 50 안 폭락 표시: ${d.alerts.length ? esc(d.alerts.join(', ')) : '없음'}</p>
    <p class="note">다음 교체: 2027년 3월 초</p></section>`;
  // movers
  const mv = live ? S.live.movers : d.movers.slice().sort((a, b) => Math.abs(b.r1d) - Math.abs(a.r1d)).slice(0, 20);
  h += `<section class="card c6"><h2>${live ? '오늘 크게 움직인 종목' : '±5% 넘게 움직인 종목'} <small>${mv.length}개 · 이름을 누르면 상세</small></h2><div class="rows">` +
    (mv.length ? mv.map((m) => {
      const c = live ? m.chg : m.r1d; const why = live ? (m.cats.length ? m.cats.join(', ') : m.news ? `기사 ${m.news}건` : '뉴스 없음') : m.news;
      return `<div class="row" data-t="${esc(m.ticker)}"><div class="rk">${S.byT[m.ticker] && S.byT[m.ticker].rank ? Math.round(S.byT[m.ticker].rank) : ''}</div><div class="nm"><b>${esc(ko(m.ticker, m.name))}</b><small>${esc([m.ticker, why].filter(Boolean).join(' · '))}</small></div>
        <div class="rt">${sp(c)}<small><a href="https://finance.yahoo.com/quote/${encodeURIComponent(m.ticker.replace('-', '.'))}/news" target="_blank" rel="noopener" onclick="event.stopPropagation()">뉴스 보기</a></small></div></div>`;
    }).join('') : '<div class="empty">없음</div>') + `</div></section>`;
  // sectors
  h += `<section class="card c6"><h2>업종 흐름 <small>종목 중앙값</small></h2><div class="tbl-wrap"><table><thead><tr><th>업종</th><th class="r">하루</th><th class="r">1개월</th><th class="r">6개월</th><th class="r">12개월</th><th class="r">200일선 위</th></tr></thead><tbody>` +
    d.sectors.map((s) => `<tr><td>${esc(s.sector)}</td><td class="r">${sp(s.r1d)}</td><td class="r">${sp(s.r1m)}</td><td class="r">${sp(s.r6m)}</td><td class="r">${sp(s.r12m)}</td><td class="r">${pc0(s.above_200d)}</td></tr>`).join('') +
    `</tbody></table></div></section>`;
  return h;
}

function vMomentum() {
  const d = S.daily; if (!d) return noData();
  let list = Object.values(S.byT).filter((o) => o.rank);
  const q = S.q.trim().toUpperCase();
  if (q) list = list.filter((o) => o.ticker.includes(q) || (o.name || '').toUpperCase().includes(q) || ko(o.ticker).includes(S.q.trim()) || (o.sector || '').includes(S.q.trim()));
  const k = S.sort.key, dir = S.sort.dir;
  const val = (o) => (k === 'p60' ? (S.predT[o.ticker] || {}).p60 : k === 'today' ? todayChg(o.ticker) : o[k]);
  list.sort((a, b) => ((val(a) ?? -1e9) > (val(b) ?? -1e9) ? 1 : -1) * dir);
  if (!q) list = list.slice(0, S.momN);
  let h = `<section class="card"><h2>모멘텀 순위 <small>6·9·12개월 상승 흐름 점수, ${esc(d.date)}</small></h2>
    <div style="display:grid;gap:10px;margin-bottom:6px"><input class="search" id="q" placeholder="종목 검색 (예: 엔비디아, NVDA, 헬스케어)" value="${esc(S.q)}">
    <div class="seg">${[20, 50, 500].map((n) => `<button data-mom="${n}" class="${S.momN === n ? 'on' : ''}">${n === 500 ? '전체' : '상위 ' + n}</button>`).join('')}
    <span class="mute" style="font-size:12.5px;align-self:center">상위 5위 = 다음 교체 후보 · 대기: 6~10위</span></div></div>`;
  if (isDesk()) {
    const cols = [['rank', '순위', 1], ['ticker', '종목', 0], ['sector', '업종', 0], ['today', '오늘', 1], ['r1m', '1개월', 1], ['r6m', '6개월', 1], ['r12m_skip1m', '12개월(최근1달 제외)', 1], ['off_high', '고점 대비', 1], ['rank_change_5d', '5일 순위 변화', 1], ['p60', 'AI 60일', 1], ['flag', '표시', 0]];
    h += `<div class="tbl-wrap"><table><thead><tr>${cols.map(([c, t, r]) => `<th class="${r ? 'r' : ''}" data-sort="${c}">${t}${k === c ? (dir > 0 ? ' ▲' : ' ▼') : ''}</th>`).join('')}</tr></thead><tbody>` +
      list.map((o) => `<tr data-t="${esc(o.ticker)}"><td class="r">${Math.round(o.rank)}</td><td><b>${esc(ko(o.ticker, o.name))}</b> <span class="mute">${esc(o.ticker)}</span></td><td>${esc(o.sector)}</td>
        <td class="r">${sp(todayChg(o.ticker))}</td><td class="r">${sp(o.r1m)}</td><td class="r">${sp(o.r6m)}</td><td class="r">${sp(o.r12m_skip1m)}</td><td class="r">${pct(o.off_high)}</td>
        <td class="r">${o.rank_change_5d ? (o.rank_change_5d > 0 ? '▲' : '▼') + Math.abs(Math.round(o.rank_change_5d)) : '–'}</td><td class="r">${pc0((S.predT[o.ticker] || {}).p60)}</td><td>${flagPill(o.flag)}</td></tr>`).join('') +
      `</tbody></table></div>`;
  } else {
    h += `<div class="rows">` + list.map((o) => stockRow(o, Math.round(o.rank), `${sp(o.r6m)}<small>6개월 · 오늘 ${pct(todayChg(o.ticker))}</small>`)).join('') + `</div>`;
  }
  return h + `</section>`;
}

function vAI() {
  const p = S.pred;
  if (!p) return `<section class="card"><h2>AI 예측</h2><div class="banner info">첫 학습은 토요일 아침에 자동으로 돌아요. 끝나면 여기에 나와요.</div></section>`;
  const b20 = p.backtest['20'], b60 = p.backtest['60'];
  const H = loadHold();
  let h = `<section class="card c7"><h2>모델 성적 <small>학습 ${esc(p.trained)} · 기준일 ${esc(p.date)}</small></h2>
    <div class="banner ${b60.useful ? 'info' : ''}">모델이 처음 보는 최근 2년(${esc(b60.test_from)}~)으로 시험했어요. AUC 0.5는 동전 던지기, 1.0은 완벽이에요. ${b60.useful ? '60일 예측은 약하지만 동전 던지기보다 나았어요.' : '아직 동전 던지기와 큰 차이가 없어요.'} 확률은 참고용이에요.</div>
    <div class="tbl-wrap" style="margin-top:10px"><table><thead><tr><th>기간</th><th class="r">AUC</th><th class="r">상위 10% 평균(SPY 대비)</th><th class="r">하위 10%</th><th class="r">전체 평균</th><th class="r">상위 20개가 SPY 이긴 비율</th></tr></thead><tbody>
    ${[['20일', b20], ['60일', b60]].map(([n, b]) => `<tr><td>${n} ${b.useful ? '' : '<span class="pill warn">약함</span>'}</td><td class="r">${b.auc.toFixed(3)}</td><td class="r">${sp(b.top10_avg)}</td><td class="r">${sp(b.bottom10_avg)}</td><td class="r">${sp(b.all_avg)}</td><td class="r">${pc0(b.top20_win)}</td></tr>`).join('')}
    </tbody></table></div>
    <p class="note">지금 S&P 500에 있는 종목으로만 과거를 학습해서(살아남은 종목만) 실제보다 좋게 나올 수 있어요. 1분 데이터 특징은 ${p.intraday_days}일치가 쌓였어요.</p></section>`;
  h += `<section class="card c5"><h2>S&P 500 (SPY) 20일 뒤</h2><div class="kpis" style="grid-template-columns:1fr 1fr">
    <div class="kpi"><div class="l">오를 확률(모델)</div><div class="v num">${pc0(p.spy.p20)}</div></div>
    <div class="kpi"><div class="l">과거에 오른 비율</div><div class="v num">${pc0(p.spy.base_up)}</div></div></div>
    <div class="banner ${p.spy.useful ? 'info' : ''}" style="margin-top:10px">${p.spy.useful ? '시험 기간에 "항상 오른다"보다 잘 맞혔어요.' : `시험 기간 적중 ${pc0(p.spy.test_hit)}로 "항상 오른다"(${pc0(p.spy.test_always_up)})보다 못했어요. 시장 방향 예측은 믿지 마세요.`}</div></section>`;
  if (H.tickers.length) {
    h += `<section class="card c6"><h2>내 보유 종목 <small>SPY를 이길 확률</small></h2><div class="rows">` + H.tickers.map((t) => {
      const q = S.predT[t] || {}; const o = S.byT[t] || { ticker: t, name: '', sector: '' };
      return stockRow(o, '', `<b class="num">${pc0(q.p60)}</b><small>60일 · 20일 ${pc0(q.p20)}</small>`);
    }).join('') + `</div></section>`;
  }
  const top = p.stocks.slice().sort((a, b) => b[4] - a[4]).slice(0, 20);
  h += `<section class="card c6"><h2>60일 확률 상위 20 <small>참고용</small></h2><div class="rows">` +
    top.map((r, i) => stockRow({ ticker: r[0], name: r[1], sector: r[2], flag: (S.byT[r[0]] || {}).flag }, i + 1, `<b class="num">${pc0(r[4])}</b><small>20일 ${pc0(r[3])}</small>`)).join('') + `</div></section>`;
  if (S.kn) {
    const K = S.kn, N = K.names, nm = (t) => N[t] || t || '–';
    const cur = K.situations.find((x) => x.key === K.now.key);
    const treeRow = (title, rows, good, bad) => `<div style="margin-top:12px"><b>${title}</b><div class="tbl-wrap"><table><thead><tr><th>상황</th><th class="r">1993~2009</th><th class="r">2010~지금</th><th>판단</th></tr></thead><tbody>` +
      rows.map((r) => { const same = r.late != null && Math.sign(r.early) === Math.sign(r.late); return `<tr><td style="white-space:normal">${esc(r.rule)}</td><td class="r">${sp(r.early)}</td><td class="r">${r.late != null ? sp(r.late) : '–'}</td><td>${same ? (r.early > 0 ? `<span class="pill hot">${good}</span>` : `<span class="pill">${bad}</span>`) : '<span class="pill warn">기간마다 다름</span>'}</td></tr>`; }).join('') + `</tbody></table></div></div>`;
    h += `<section class="card"><h2>상황별 지식 <small>1993~2009년으로 배우고 2010년~지금으로 확인 · ${esc(K.date)}</small></h2>
      <div class="banner info"><b>지금 상황:</b> ${esc(K.now.trend)} · ${esc(K.now.fear)} · ${esc(K.now.dd)} (VIX ${K.now.vix.toFixed(1)}, 고점 대비 ${pct(K.now.ddv)}, 200일선 대비 ${pct(K.now.ma200)})${cur ? ` — 과거 ${cur.days.toLocaleString()}일 · 3개월 뒤 SPY 평균 ${pct(cur.spy3)}, 오른 비율 ${pc0(cur.spy_win)} · 가장 잘 통한 도구: ${esc(nm(cur.best_all))}${cur.stable ? ' (두 기간 모두 같음)' : ' (기간마다 달랐음)'}` : ''}</div>
      <p style="margin:12px 0 4px"><b>두 기간 모두에서 통한 지식</b> (3개월 뒤, SPY와 비교)</p>
      ${treeRow('레버리지(선물 2배)를 쓰면 SPY보다 나았나', K.trees.lever, '레버리지 유리', '레버리지 불리')}
      ${treeRow('풋옵션 보험을 사면 SPY보다 나았나', K.trees.hedge, '보험 유리', '보험 손해')}
      ${treeRow('현금으로 피하면 SPY보다 나았나', K.trees.cash, '현금 유리', '현금 손해')}
      <p style="margin:14px 0 4px"><b>상황표</b> (자주 나온 순 · 3개월 뒤 기준, 꼬리 위험을 감안해 고른 최선의 도구)</p>
      <div class="tbl-wrap"><table><thead><tr><th>상황</th><th class="r">날 수</th><th class="r">SPY 3개월</th><th class="r">SPY 오른 비율</th><th>최선 (1993~2009)</th><th>최선 (2010~)</th></tr></thead><tbody>` +
      K.situations.slice(0, 14).map((x) => `<tr ${x.key === K.now.key ? 'style="background:#EEF4FF;font-weight:600"' : ''}><td style="white-space:normal">${esc(x.key)}</td><td class="r">${x.days.toLocaleString()}</td><td class="r">${sp(x.spy3)}</td><td class="r">${pc0(x.spy_win)}</td><td>${esc(nm(x.best_early))}</td><td>${esc(nm(x.best_late))} ${x.stable ? '<span class="pill hot">같음</span>' : ''}</td></tr>`).join('') + `</tbody></table></div>
      <div class="banner" style="margin-top:12px">이 상황표를 그대로 규칙으로 썼다면(1993~2009년 최선 도구를 2010년부터 적용) 연 ${pct(K.oos.cagr)}, 최대 하락 ${pct(K.oos.mdd, 0)}였어요. SPY만 들고 있으면 연 ${pct(K.oos.spy_cagr)}, 최대 하락 ${pct(K.oos.spy_mdd, 0)}였어요. 상황별 "최선의 도구"는 시대마다 자주 바뀌어서, 표만 보고 갈아타면 오히려 손해였어요. 두 기간에 모두 통한 몇 가지 지식만 참고하세요.</div></section>`;
  }
  if (S.opt) {
    const O = S.opt, q = O.quality;
    const cfg = Object.values(O.configs);
    h += `<section class="card"><h2>최적화 실험 결과 <small>${O.n_configs}가지 조합 · 고르는 기간 ${esc(O.valid[0].slice(0, 4))}~${esc(O.valid[1].slice(0, 4))} · 시험 기간 ${esc(O.test[0].slice(0, 4))}~${esc(O.test[1].slice(0, 7))}</small></h2>
      <div class="banner info">그 시점의 S&P 500 종목(나중에 빠진 종목 포함)으로, AI를 분기마다 그때까지의 데이터로만 다시 학습해서 시험했어요. SEC 재무 데이터(이익 대비 주가, 자산 대비 주가, 회사 크기)도 넣었어요. 매일 1,000원, 수수료 0.1%, 원화 기준이에요.</div>
      <div class="kpis" style="margin-top:12px">
      <div class="kpi"><div class="l">AI 20일 예측 정확도</div><div class="v num">${q.p20_test.toFixed(2)}</div><div class="s">시험 AUC · 0.5 = 동전</div></div>
      <div class="kpi"><div class="l">AI 60일 예측 정확도</div><div class="v num">${q.p60_test.toFixed(2)}</div><div class="s">고르는 기간 ${q.p60_valid.toFixed(2)}</div></div>
      <div class="kpi"><div class="l">V자 반등 정확도</div><div class="v num">${q.reb_test.toFixed(2)}</div><div class="s">고르는 기간 ${q.reb_valid.toFixed(2)} · 가장 쓸 만함</div></div>
      <div class="kpi"><div class="l">고른 성적 → 시험 성적 연관</div><div class="v num">${O.corr.toFixed(2)}</div><div class="s">0이면 연관 없음</div></div></div>
      <div class="tbl-wrap" style="margin-top:12px"><table><thead><tr><th>방식</th><th class="r">고르는 기간 연수익</th><th class="r">최대 하락</th><th class="r">시험 기간 연수익</th><th class="r">최대 하락</th></tr></thead><tbody>` +
      cfg.map((c) => `<tr><td>${esc(c.label)}</td><td class="r">${sp(c.valid.irr)}</td><td class="r">${pct(c.valid.mdd, 0)}</td><td class="r">${sp(c.test.irr)}</td><td class="r">${pct(c.test.mdd, 0)}</td></tr>`).join('') +
      `<tr><td>SPY</td><td class="r">${sp(O.spy.valid.irr)}</td><td class="r">${pct(O.spy.valid.mdd, 0)}</td><td class="r">${sp(O.spy.test.irr)}</td><td class="r">${pct(O.spy.test.mdd, 0)}</td></tr></tbody></table></div>
      <p class="note">고르는 기간에 1등이던 조합이 시험 기간에도 1등이라는 보장이 없었어요(${O.n_configs}개 조합에서 연관 ${O.corr.toFixed(2)}). 고르는 기간 상위 20% 조합의 시험 성적 ${pct(O.top20_test, 0)} vs 하위 20% ${pct(O.bottom20_test, 0)}. 그래서 규칙을 바꾸지 않고, 계속 지켜볼 후보로만 표시해요. 시험 기간은 반도체 급등장이라 모든 수익률이 높게 나왔어요.</p></section>`;
  }
  if (p.rebound) {
    const R = p.rebound, held = new Set(H.tickers);
    h += `<section class="card"><h2>V자 반등 확률 <small>60일 고점보다 ${Math.round(-R.def_dd * 100)}% 넘게 빠진 종목 ${R.stocks.length}개</small></h2>
      <div class="banner ${R.useful ? 'info' : ''}">"V자 반등" = 앞으로 ${R.def_days}거래일 안에 빠진 폭의 절반 이상을 되찾는 것. 모델이 처음 보는 기간(${esc(R.test_from)}~)으로 시험하면 이렇게 빠진 종목 중 평균 ${pc0(R.base)}가 반등했고, 모델이 확률 상위 20%로 고른 종목은 ${pc0(R.top20pct_hit)}가 반등했어요(AUC ${R.auc != null ? R.auc.toFixed(2) : '–'}). ${R.useful ? '아무거나 고르는 것보다는 나았지만, 높은 확률도 대부분 50% 아래예요.' : '아직 우연과 큰 차이가 없어요.'}</div>
      <div class="tbl-wrap" style="margin-top:10px"><table><thead><tr><th class="r">#</th><th>종목</th><th>업종</th><th class="r">반등 확률</th><th class="r">60일 고점 대비</th><th class="r">최근 5일</th><th class="r">고점 이후</th><th>내 보유</th></tr></thead><tbody>` +
      R.stocks.slice(0, isDesk() ? 30 : 15).map((r, i) => `<tr data-t="${esc(r[0])}"><td class="r">${i + 1}</td><td><b>${esc(ko(r[0], r[1]))}</b> <span class="mute">${esc(r[0])}</span></td><td>${esc(r[2])}</td><td class="r"><b>${pc0(r[3])}</b></td><td class="r">${pct(r[4])}</td><td class="r">${sp(r[5])}</td><td class="r">${r[6]}일</td><td>${held.has(r[0]) ? '<span class="pill hot">보유</span>' : ''}</td></tr>`).join('') +
      `</tbody></table></div>
      <p class="note">조금 빠진 종목일수록 절반 회복에 필요한 상승폭이 작아서 확률이 높게 나오는 경향이 있어요. 과거 통계일 뿐이고, 많이 빠진 종목은 더 빠지기도 해요.</p></section>`;
  }
  h += `<section class="card"><h2>실전 성적표 <small>매주 예측을 저장하고 20거래일 뒤 채점</small></h2>` + (p.scoreboard.length
    ? `<div class="tbl-wrap"><table><thead><tr><th>예측일</th><th>상태</th><th class="r">AUC</th><th class="r">상위 20개 SPY 이긴 비율</th><th class="r">상위 20개 평균</th><th class="r">전체 평균</th><th class="r">SPY 예측 → 결과</th></tr></thead><tbody>` +
      p.scoreboard.map((s) => `<tr><td>${esc(s.date)}</td><td>${esc(s.status)}</td><td class="r">${s.auc != null ? s.auc.toFixed(3) : '–'}</td><td class="r">${pc0(s.top20_win)}</td><td class="r">${sp(s.top20_avg)}</td><td class="r">${sp(s.all_avg)}</td><td class="r">${s.spy_p20 != null ? pc0(s.spy_p20) + ' → ' + (s.spy_up ? '올랐음' : '내렸음') : '–'}</td></tr>`).join('') + `</tbody></table></div>`
    : `<div class="empty">첫 채점은 첫 예측 4주 뒤예요.</div>`) + `</section>`;
  return h;
}

/* simulation (same numbers as the app design) */
const ASSETS = [['SPY', 'SPY'], ['QQQ', 'QQQ'], ['BRK-B', '버크셔'], ['MOM5', '모멘텀 5종목'], ['MOM10', '모멘텀 10종목']];
const COMBOS = [
  { id: 'mine', label: '내 전략', sub: 'SPY 80 · 모멘텀5 20', w: { SPY: 0.8, MOM5: 0.2 } },
  { id: 'spy', label: 'SPY만', sub: 'SPY 100', w: { SPY: 1 } },
  { id: 'qqq', label: 'QQQ만', sub: 'QQQ 100', w: { QQQ: 1 } },
  { id: 'mix', label: '3종 혼합', sub: 'SPY 35 · 버크셔 35 · QQQ 30', w: { SPY: 0.35, 'BRK-B': 0.35, QQQ: 0.3 } },
  { id: 'm10', label: '모멘텀10 30%', sub: 'SPY 70 · 모멘텀10 30', w: { SPY: 0.7, MOM10: 0.3 } },
  { id: 'm5', label: '모멘텀5만', sub: '모멘텀5 100', w: { MOM5: 1 } },
  { id: 'custom', label: '직접 조합', sub: '비율 직접 선택', w: null }
];
const AMOUNTS = { lump: [1000000, 10000000, 100000000], monthly: [30000, 150000, 1000000] };
const SIM = { paperSort: 'ret', rotN: 5, rotK: 63, rotFee: 0, tab: 'combo', cohort: 0, sort100: 'rank', combo: 'mine', year: 2016, mode: 'lump', amount: 10000000, cw: { SPY: 60, QQQ: 20, 'BRK-B': 0, MOM5: 20, MOM10: 0 } };
function simRun(w, s, amount, mode) {
  const D = S.sim, n = D.months.length; let usd = 0, inv = 0, idx = 1, peak = 1, mdd = 0; const path = [];
  for (let i = s; i < n; i++) {
    const fxPrev = i === 0 ? D.fx0 : D.fx[i - 1];
    if (mode === 'lump' && i === s) { usd = amount / fxPrev; inv = amount; }
    if (mode === 'monthly') { usd += amount / fxPrev; inv += amount; }
    let r = 0; for (const k in w) r += w[k] * D[k][i];
    usd *= 1 + r; idx *= 1 + r; peak = Math.max(peak, idx); mdd = Math.min(mdd, idx / peak - 1);
    path.push({ v: usd * D.fx[i], inv });
  }
  const fin = path[path.length - 1].v, yrs = (n - s) / 12;
  return { path, fin, inv, ret: fin / inv - 1, cagr: mode === 'lump' ? Math.pow(fin / inv, 1 / yrs) - 1 : null, mdd };
}
function simTabs() {
  return `<section class="card" style="padding:10px 12px"><div class="seg">${[['agent', 'AI 모의투자 (매일 $1,000 · 레버리지·옵션)'], ['combo', '조합 시뮬레이션'], ['rotate', '2016년부터 매일 1,000원'], ['top100', '상위 100 하루 1,000원씩'], ['paper', '매일 전 종목 10만원 (실전)']].map(([v, t]) => `<button data-sim="tab" data-v="${v}" class="${SIM.tab === v ? 'on' : ''}">${t}</button>`).join('')}</div></section>`;
}
function vSim100() {
  const X = S.s100;
  if (!X) return simTabs() + `<section class="card"><div class="empty">내일 아침 통계가 돌면 여기에 나와요.</div></section>`;
  const list = [['past', X.past]].concat(X.live.map((c, i) => ['live' + i, c]));
  const cur = list[Math.min(SIM.cohort, list.length - 1)];
  const c = cur[1], isPast = cur[0] === 'past';
  let h = simTabs();
  h += `<section class="card c5"><h2>어떤 실험인가요</h2>
    <p style="margin:0 0 10px">그날 모멘텀 순위 상위 100개 종목에 <b>각각 매일 1,000원씩</b>(하루 합계 10만 원) 넣고 3개월(63거래일) 동안 어떻게 됐는지 봐요. 비교용으로 같은 돈을 매일 SPY에 넣었을 때도 계산해요.</p>
    <div class="seg">${list.map(([k, x], i) => `<button data-sim="cohort" data-v="${i}" class="${SIM.cohort === i ? 'on' : ''}">${k === 'past' ? '지난 3개월 (완료)' : esc(x.start) + ' 시작 ' + (x.done ? '(완료)' : '(' + x.days + '/63일)')}</button>`).join('')}</div>
    <p class="note">진행 중 실험은 오늘(${esc(X.live.length ? X.live[X.live.length - 1].start : '')}) 시작했고 매일 아침 자동으로 업데이트돼요. 3개월이 끝나면 그날 상위 100으로 새 실험이 시작돼요. 달러 수익률 기준이며 환율 변화와 세금·수수료는 빼고 계산해요.</p></section>`;
  const diff = c.value - c.spy_value;
  h += `<section class="card c7"><h2>${isPast ? '지난 3개월 결과' : '진행 상황'} <small>${esc(c.start)} ~ ${esc(c.end)} · ${c.days}거래일</small></h2>
    <div class="kpis"><div class="kpi"><div class="l">넣은 돈</div><div class="v num">${won(c.invested)}</div><div class="s">100종목 × ${c.days}일 × 1,000원</div></div>
    <div class="kpi"><div class="l">지금 평가금액</div><div class="v num">${won(c.value)}</div><div class="s">${sp(c.ret)}</div></div>
    <div class="kpi"><div class="l">SPY에 똑같이 넣었다면</div><div class="v num">${won(c.spy_value)}</div><div class="s ${cls(diff)}">상위 100 쪽이 ${won(Math.abs(diff))} ${diff >= 0 ? '많음' : '적음'}</div></div>
    <div class="kpi"><div class="l">수익 난 종목</div><div class="v num">${pc0(c.win_share)}</div><div class="s">SPY보다 나은 종목 ${pc0(c.beat_spy_share)}</div></div></div>
    <div style="margin-top:14px">${lineChart([{ v: c.line.map((x) => x[1]), color: '#8E8E93', w: 1.5, dash: true }, { v: c.line.map((x) => x[3]), color: '#1C1C1E', w: 1.6 }, { v: c.line.map((x) => x[2]), color: '#007AFF', w: 2.4, fill: true }], { h: 200 })}</div>
    ${legend([['#007AFF', '상위 100 합계'], ['#1C1C1E', 'SPY'], ['#8E8E93', '넣은 돈']])}</section>`;
  const st = c.stocks.slice();
  const key = { rank: (r) => r[1], ret: (r) => -r[4], name: (r) => ko(r[0]) }[SIM.sort100];
  st.sort((a, b) => (key(a) > key(b) ? 1 : -1));
  h += `<section class="card"><h2>종목별 결과 <small>${st.length}종목</small></h2>
    <div class="seg" style="margin-bottom:8px">${[['rank', '시작 순위순'], ['ret', '수익률순'], ['name', '이름순']].map(([v, t]) => `<button data-sim="sort100" data-v="${v}" class="${SIM.sort100 === v ? 'on' : ''}">${t}</button>`).join('')}</div>`;
  if (isDesk()) {
    h += `<div class="tbl-wrap"><table><thead><tr><th class="r">시작 순위</th><th>종목</th><th>업종</th><th class="r">넣은 돈</th><th class="r">평가금액</th><th class="r">수익률</th><th class="r">주가 변화</th><th class="r">지금 순위</th></tr></thead><tbody>` +
      st.map((r) => { const o = S.byT[r[0]] || {}; return `<tr data-t="${esc(r[0])}"><td class="r">${r[1]}</td><td><b>${esc(ko(r[0], o.name))}</b> <span class="mute">${esc(r[0])}</span></td><td>${esc(o.sector || '')}</td><td class="r">${won(r[2])}</td><td class="r">${won(r[3])}</td><td class="r">${sp(r[4])}</td><td class="r">${sp(r[5])}</td><td class="r">${o.rank ? Math.round(o.rank) : '–'}</td></tr>`; }).join('') + `</tbody></table></div>`;
  } else {
    h += `<div class="rows">` + st.map((r) => { const o = S.byT[r[0]] || { ticker: r[0], name: '', sector: '' }; return stockRow({ ...o, ticker: r[0] }, r[1], `${sp(r[4])}<small>${won(r[3])}</small>`); }).join('') + `</div>`;
  }
  return h + `<p class="note">시작 순위 = 실험 첫날의 모멘텀 순위. 과거 기록일 뿐 앞으로를 보장하지 않아요.</p></section>`;
}
function vRotate() {
  const X = S.rot;
  if (!X || !X.grid) return simTabs() + noData();
  const g = X.grid[SIM.rotN + '_' + SIM.rotK], fee = SIM.rotFee === 1;
  const kLabel = (k) => (X.ks.find((x) => x[0] === k) || [0, k + '일'])[1];
  const V = fee ? g.fee_value : g.value, I = fee ? g.fee_irr : g.irr;
  const diff = V - X.spy.value;
  let h = simTabs();
  h += `<section class="card c5"><h2>조건</h2>
    <p style="margin:0 0 12px">${esc(X.start)}부터 거래일마다 <b>1,000원</b>을 그때의 모멘텀 상위 N개 종목에 똑같이 나눠 넣어요. 정한 주기마다 순위를 다시 보고, 빠진 종목은 팔아서 새로 들어온 종목을 사요. 남은 종목은 그대로 둬요.</p>
    <div class="note" style="margin:0 0 6px">상위 몇 개</div>
    <div class="seg">${X.ns.map((n) => `<button data-sim="rotN" data-v="${n}" class="${SIM.rotN === n ? 'on' : ''}">${n}</button>`).join('')}</div>
    <div class="note" style="margin:12px 0 6px">종목 바꾸는 주기</div>
    <div class="seg">${X.ks.map(([k, l]) => `<button data-sim="rotK" data-v="${k}" class="${SIM.rotK === k ? 'on' : ''}">${l}</button>`).join('')}</div>
    <div class="note" style="margin:12px 0 6px">수수료</div>
    <div class="seg">${[[0, '없음'], [1, '사고팔 때마다 0.1%']].map(([v, l]) => `<button data-sim="rotFee" data-v="${v}" class="${SIM.rotFee === v ? 'on' : ''}">${l}</button>`).join('')}</div>
    <p class="note">그 시점의 S&P 500 종목만으로 뽑았고, 뽑는 날 폭락 표시가 있는 종목은 뺐어요. 원화는 그 달 환율, 세금은 빼고 계산했어요. 1주 = 5거래일, 1개월 = 21거래일, 3개월 = 63거래일.</p></section>`;
  h += `<section class="card c7"><h2>상위 ${SIM.rotN} · ${kLabel(SIM.rotK)}마다 교체 <small>${esc(X.start)} ~ ${esc(X.end)}</small></h2>
    <div class="kpis"><div class="kpi"><div class="l">넣은 돈</div><div class="v num">${won(X.invested)}</div><div class="s">매일 1,000원</div></div>
    <div class="kpi"><div class="l">지금 평가금액</div><div class="v num">${won(V)}</div><div class="s">${sp(V / X.invested - 1, 0)}</div></div>
    <div class="kpi"><div class="l">SPY에 똑같이 넣었다면</div><div class="v num">${won(X.spy.value)}</div><div class="s ${cls(diff)}">이 전략이 ${won(Math.abs(diff))} ${diff >= 0 ? '많음' : '적음'}</div></div>
    <div class="kpi"><div class="l">연 수익률(넣은 시점 반영)</div><div class="v">${sp(I)}</div><div class="s">SPY ${pct(X.spy.irr)}</div></div></div>
    <div style="margin-top:14px">${lineChart([{ v: X.inv_line, color: '#8E8E93', w: 1.5, dash: true }, { v: X.spy.line, color: '#1C1C1E', w: 1.6 }, { v: g.line, color: '#007AFF', w: 2.4, fill: true }], { h: 220 })}</div>
    ${legend([['#007AFF', '이 전략(수수료 없음)'], ['#1C1C1E', 'SPY'], ['#8E8E93', '넣은 돈']])}
    <p class="note">최고점 대비 가장 크게 빠졌을 때 ${pct(g.mdd, 0)} (SPY ${pct(X.spy.mdd, 0)}) · 교체 주기 중 오른 비율 ${pc0(g.win)} · 10년간 사고판 횟수 ${g.trades.toLocaleString()}번</p></section>`;
  // heatmap
  const cell = (n, k) => { const x = X.grid[n + '_' + k]; return fee ? x.fee_irr : x.irr; };
  const color = (v) => { const d = v - X.spy.irr; const a = Math.min(Math.abs(d) / 0.25, 1); return d >= 0 ? `rgba(217,45,32,${0.08 + a * 0.5})` : `rgba(29,78,216,${0.08 + a * 0.5})`; };
  h += `<section class="card"><h2>한눈에 비교: 연 수익률 <small>${fee ? '수수료 0.1% 반영' : '수수료 없음'} · 빨강 = SPY(${pct(X.spy.irr)})보다 좋음, 파랑 = 나쁨 · 칸을 누르면 위에 표시</small></h2>
    <div class="tbl-wrap"><table><thead><tr><th>상위</th>${X.ks.map(([k, l]) => `<th class="r">${l}</th>`).join('')}</tr></thead><tbody>` +
    X.ns.map((n) => `<tr><td><b>${n}</b></td>${X.ks.map(([k]) => { const v = cell(n, k); const on = n === SIM.rotN && k === SIM.rotK; return `<td class="r" data-sim="rotNK" data-v="${n}_${k}" style="background:${color(v)};${on ? 'outline:2px solid #1C1C1E;outline-offset:-2px;font-weight:700' : ''}">${pct(v)}</td>`; }).join('')}</tr>`).join('') +
    `</tbody></table></div>
    <p class="note">종목 수가 적을수록, 특히 상위 1~5개는 결과가 몇몇 대박 종목(2026년 메모리 반도체 등)에 크게 좌우돼요. 매일 바꾸면 사고파는 횟수가 많아져서 수수료를 넣으면 수익이 크게 줄어요. 과거 모의투자이고 앞으로를 보장하지 않아요.</p></section>`;
  h += `<section class="card c6"><h2>연도별 <small>그해 말 평가금액</small></h2><div class="tbl-wrap"><table><thead><tr><th>연도</th><th class="r">넣은 돈</th><th class="r">이 전략</th><th class="r">SPY</th></tr></thead><tbody>` +
    X.years.map((y, i) => `<tr><td>${y}</td><td class="r">${won(X.inv_years[i])}</td><td class="r">${won(g.years_v[i])} <span class="mute">${pct(g.years_v[i] / X.inv_years[i] - 1, 0)}</span></td><td class="r">${won(X.spy.years[i])} <span class="mute">${pct(X.spy.years[i] / X.inv_years[i] - 1, 0)}</span></td></tr>`).join('') + `</tbody></table></div></section>`;
  const best = Object.entries(X.grid).map(([key, x]) => [key, fee ? x.fee_irr : x.irr, x.mdd]).sort((a, b) => b[1] - a[1]).slice(0, 8);
  h += `<section class="card c6"><h2>연 수익률 높은 조합 <small>${fee ? '수수료 반영' : '수수료 없음'}</small></h2><div class="rows">` +
    best.map(([key, v, m], i) => { const [n, k] = key.split('_').map(Number); return `<div class="row" data-sim="rotNK" data-v="${key}"><div class="rk">${i + 1}</div><div class="nm"><b>상위 ${n} · ${kLabel(k)}마다</b><small>최대 하락 ${pct(m, 0)}</small></div><div class="rt">${sp(v)}</div></div>`; }).join('') + `</div></section>`;
  return h;
}
function vPaper() {
  const X = S.paper;
  let h = simTabs();
  if (!X) return h + `<section class="card"><div class="banner info">실전 기록은 미국장이 끝난 다음 날 아침 통계 때 시작돼요. 첫 기록이 쌓이면 여기에 나와요.</div></section>`;
  const nStocks = X.stocks.length, diff = X.value - X.spy_value;
  h += `<section class="card c5"><h2>어떤 실험인가요</h2>
    <p style="margin:0 0 10px">${esc(X.start)}부터 미국장이 열린 날마다, 그날 종가로 <b>S&P 500 모든 종목(${nStocks}개)에 각각 10만 원씩</b> 가상으로 사요(하루 약 ${won(X.per * nStocks)}). 실제 돈은 들어가지 않아요.</p>
    <p style="margin:0 0 10px">살 때마다 그날 시스템이 보여 준 신호도 같이 저장해요: 모멘텀 순위, 폭락 표시, AI 20·60일 확률, V자 반등 확률, 60일 고점 대비. 시간이 지나면 <b>어떤 신호로 산 것이 잘 됐는지</b>, V자 반등 확률이 실제로 맞았는지가 아래 표에 쌓여요.</p>
    <div class="banner info" style="margin-bottom:8px">${esc(X.start)} ~ ${esc(X.live_start || '')} 전까지는 과거 데이터로 채운 기록이에요. 그날까지 알 수 있던 정보만 썼고, AI 확률은 그 이전 데이터로만 학습한 모델이 냈어요. ${esc(X.live_start || '')}부터는 매일 실제로 쌓이는 기록이에요. 지금 S&P 500 종목만 대상이라 중간에 빠진 종목은 없어서, 결과가 실제보다 조금 좋게 나올 수 있어요.</div>
    <p class="note">비교용으로 같은 날 같은 돈을 SPY에 넣은 결과도 계산해요. 원화는 매일 환율(${X.fx_est ? '추정' : '실시간'}, 지금 ${Math.round(X.fx).toLocaleString()}원/달러)로 바꿨어요.</p></section>`;
  h += `<section class="card c7"><h2>지금까지 <small>${esc(X.start)} ~ ${esc(X.last)} · ${X.days}거래일</small></h2>
    <div class="kpis"><div class="kpi"><div class="l">넣은 돈</div><div class="v num">${won(X.invested)}</div><div class="s">${X.days}일 × ${nStocks}종목 × 10만 원</div></div>
    <div class="kpi"><div class="l">지금 평가금액</div><div class="v num">${won(X.value)}</div><div class="s">${sp(X.value / X.invested - 1)}</div></div>
    <div class="kpi"><div class="l">SPY에 똑같이 넣었다면</div><div class="v num">${won(X.spy_value)}</div><div class="s ${cls(diff)}">전 종목 쪽이 ${won(Math.abs(diff))} ${diff >= 0 ? '많음' : '적음'}</div></div>
    <div class="kpi"><div class="l">오른 종목</div><div class="v num">${pc0(X.stocks.filter((r) => r[3] > 0).length / Math.max(nStocks, 1))}</div><div class="s">${nStocks}종목 중</div></div></div>
    ${X.line.length > 1 ? `<div style="margin-top:14px">${lineChart([{ v: X.line.map((x) => x[1]), color: '#8E8E93', w: 1.5, dash: true }, { v: X.line.map((x) => x[3]), color: '#1C1C1E', w: 1.6 }, { v: X.line.map((x) => x[2]), color: '#007AFF', w: 2.4, fill: true }], { h: 200 })}</div>${legend([['#007AFF', '전 종목'], ['#1C1C1E', 'SPY'], ['#8E8E93', '넣은 돈']])}` : '<p class="note">이틀째부터 그래프가 그려져요.</p>'}</section>`;
  const T = X.tables;
  const tbl = (title, rows, sub) => `<section class="card c6"><h2>${title} <small>${sub}</small></h2><div class="tbl-wrap"><table><thead><tr><th>신호</th><th class="r">산 횟수</th><th class="r">지금까지</th><th class="r">오른 비율</th><th class="r">5거래일 뒤</th><th class="r">20거래일 뒤</th></tr></thead><tbody>` +
    rows.map((r) => `<tr><td>${esc(r.label)}</td><td class="r">${r.n.toLocaleString()}</td><td class="r">${sp(r.now)}</td><td class="r">${pc0(r.win)}</td><td class="r">${r.f5_n ? sp(r.f5) : '<span class="mute">대기</span>'}</td><td class="r">${r.f20_n ? sp(r.f20) : '<span class="mute">대기</span>'}</td></tr>`).join('') + `</tbody></table></div></section>`;
  h += tbl('모멘텀 순위별', T.rank, '산 날의 순위') + tbl('V자 반등 확률별', T.reb, '15% 넘게 빠진 종목만') + tbl('AI 60일 확률별', T.p60, 'SPY 이길 확률') + tbl('60일 고점 대비별', T.dd60, '산 날 기준');
  h += `<section class="card"><h2>V자 반등 실전 채점 <small>산 날부터 20거래일 안에 빠진 폭의 절반 이상 회복했나</small></h2>` + (X.vrebound.length
    ? `<div class="tbl-wrap"><table><thead><tr><th>예측 확률</th><th class="r">대상</th><th class="r">채점 끝</th><th class="r">지금까지 반등</th><th class="r">20일 지나 확정된 반등률</th></tr></thead><tbody>` +
      X.vrebound.map((r) => `<tr><td>${esc(r.label)}</td><td class="r">${r.n}</td><td class="r">${r.done}</td><td class="r">${pc0(r.hit_so_far)}</td><td class="r">${r.hit_done != null ? pc0(r.hit_done) : '<span class="mute">대기</span>'}</td></tr>`).join('') + `</tbody></table></div><p class="note">확률이 높은 칸일수록 실제 반등률이 높으면 모델이 실전에서도 통하는 거예요.</p>`
    : `<div class="empty">V자 반등 확률은 토요일 AI 학습 뒤부터 기록돼요.</div>`) + `</section>`;
  const st = X.stocks.slice();
  const key = { ret: (r) => -r[3], name: (r) => ko(r[0]), value: (r) => -r[2] }[SIM.paperSort];
  st.sort((a, b) => (key(a) > key(b) ? 1 : -1));
  h += `<section class="card"><h2>종목별 <small>${nStocks}종목</small></h2><div class="seg" style="margin-bottom:8px">${[['ret', '수익률순'], ['name', '이름순']].map(([v, t]) => `<button data-sim="paperSort" data-v="${v}" class="${SIM.paperSort === v ? 'on' : ''}">${t}</button>`).join('')}</div><div class="rows">` +
    st.slice(0, isDesk() ? 60 : 30).map((r) => { const o = S.byT[r[0]] || { ticker: r[0], name: '', sector: '' }; return stockRow({ ...o, ticker: r[0] }, o.rank ? Math.round(o.rank) : '', `${sp(r[3])}<small>${won(r[2])}</small>`); }).join('') +
    `</div><p class="note">${isDesk() ? 60 : 30}개까지 표시 · 왼쪽 숫자는 지금 모멘텀 순위 · 가상 투자이며 세금·수수료는 빼고 계산해요.</p></section>`;
  return h;
}
function vAgent() {
  const X = S.agent;
  let h = simTabs();
  if (!X) return h + `<section class="card"><div class="empty">내일 아침 통계 때 첫 기록이 만들어져요.</div></section>`;
  const usd = (v) => '$' + Math.round(v).toLocaleString('en-US');
  const diff = X.value - X.spy_value;
  const PAL = ['#1C1C1E', '#8E8E93', '#F79009', '#7A5AF8', '#C11574', '#D92D20', '#0BA5EC', '#175CD3', '#12B76A', '#66C61C', '#FDB022', '#B42318', '#007AFF', '#027A48'];
  const keys = X.arm_order || Object.keys(X.arms);
  const COL = {}; keys.forEach((k, i) => (COL[k] = PAL[i % PAL.length]));
  h += `<section class="card c5"><h2>어떻게 움직이나요</h2>
    <p style="margin:0 0 10px">미국장이 열린 날마다 <b>가상 1,000달러</b>가 들어와요(실제 돈 아님). AI가 ${keys.length}가지 도구 중 어디에 얼마나 넣을지 정해요: SPY·QQQ·국채, <b>2배·3배 레버리지, 선물 2배, 인버스, 콜옵션, 풋옵션 보험</b>, 그리고 이 시스템의 종목 전략(모멘텀·AI 60일·V자 반등).</p>
    <p style="margin:0 0 10px"><b>학습:</b> 시장 상황(VIX 공포지수, 고점 대비 하락, 200일선, 최근 1·3개월 흐름, 실제 변동성, 옵션 보험료, 금리)을 보고 각 도구의 다음 한 달 수익을 예측하는 모델을, 1993년부터 그때까지 알 수 있던 데이터로만 분기마다 다시 학습해요. 예측 수익 ÷ 위험이 높은 도구에 더 넣어요. 종목 전략은 최근 60일 성적으로 채점해요.</p>
    <p style="margin:0 0 10px"><b>안전장치:</b> 한 도구 최대 40%, 옵션 합계 20%, 인버스 20%, 전체 레버리지 2배 이하. 21거래일마다 비중을 다시 맞춰요(수수료 0.1%).</p>
    <p class="note">레버리지는 매일 재설정 방식(SSO·UPRO·TQQQ와 같음, 실제 상품과 상관 0.999로 검증), 옵션은 VIX를 변동성으로 쓴 블랙-숄즈 가격이라 실제 호가와 차이가 있어요.</p>
    <div class="banner info">${esc(X.start)} ~ ${esc(X.live_start)} 전까지는 그날 알 수 있던 신호만으로 다시 재생한 기록이고, 그 뒤로는 매일 실제로 쌓여요. 지금 S&P 500 종목만 대상이라 결과가 실제보다 조금 좋게 나올 수 있어요.</div></section>`;
  h += `<section class="card c7"><h2>지금까지 <small>${esc(X.start)} ~ ${esc(X.last)} · ${X.days}거래일</small></h2>
    <div class="kpis"><div class="kpi"><div class="l">넣은 돈 (가상)</div><div class="v num">${usd(X.invested)}</div><div class="s">매일 $1,000</div></div>
    <div class="kpi"><div class="l">AI 계좌 평가금액</div><div class="v num">${usd(X.value)}</div><div class="s">${sp(X.value / X.invested - 1)}</div></div>
    <div class="kpi"><div class="l">매일 SPY만 샀다면</div><div class="v num">${usd(X.spy_value)}</div><div class="s">${sp(X.spy_value / X.invested - 1)}</div></div>
    <div class="kpi"><div class="l">AI − SPY</div><div class="v num ${cls(diff)}">${diff >= 0 ? '+' : '−'}${usd(Math.abs(diff))}</div><div class="s">달러 기준</div></div></div>
    <div style="margin-top:14px">${lineChart([{ v: X.line.map((x) => x[1]), color: '#8E8E93', w: 1.5, dash: true }, { v: X.line.map((x) => x[3]), color: '#1C1C1E', w: 1.6 }, { v: X.line.map((x) => x[2]), color: '#007AFF', w: 2.4, fill: true }], { h: 210 })}</div>
    ${legend([['#007AFF', 'AI 계좌'], ['#1C1C1E', '매일 SPY'], ['#8E8E93', '넣은 돈']])}</section>`;
  // weights stacked bars
  const W = X.weights, step = Math.max(1, Math.floor(W.length / 60)), WW = W.filter((_, i) => i % step === 0 || i === W.length - 1);
  const bw = 640 / WW.length;
  let bars = '';
  WW.forEach((r, i) => { let y = 0; keys.forEach((k, j) => { const hgt = r[j + 1] * 160; bars += `<rect x="${(i * bw).toFixed(1)}" y="${y.toFixed(1)}" width="${(bw - 0.5).toFixed(1)}" height="${hgt.toFixed(1)}" fill="${COL[k]}" opacity=".85"/>`; y += hgt; }); });
  h += `<section class="card c6"><h2>전략별 비중이 어떻게 바뀌었나 <small>${esc(WW[0][0])} → ${esc(WW[WW.length - 1][0])}</small></h2>
    <svg class="chart" viewBox="0 0 640 160" preserveAspectRatio="none" style="aspect-ratio:640/160">${bars}</svg>${legend(keys.map((k) => [COL[k], X.arms[k]]))}</section>`;
  h += `<section class="card c6"><h2>전략 성적표 <small>AI가 정한 목표 비중 · 실제 비중은 21거래일마다 맞춰요</small></h2><div class="tbl-wrap"><table><thead><tr><th>전략</th><th class="r">목표 비중</th><th class="r">최근 60일</th><th class="r">전체 기간</th><th class="r">AI 예측(연)</th><th class="r">AI가 넣어 둔 돈</th></tr></thead><tbody>` +
    X.arm_stats.map((a) => `<tr><td><span style="display:inline-block;width:8px;height:8px;border-radius:2px;background:${COL[a.arm]};margin-right:6px"></span>${esc(a.name)}</td><td class="r"><b>${pc0(a.weight)}</b></td><td class="r">${sp(a.r60)}</td><td class="r">${a.arm === 'CASH' ? '–' : sp(a.total, 0)}</td><td class="r">${a.pred != null ? sp(a.pred, 0) : '<span class="mute">60일 성적</span>'}</td><td class="r">${usd(a.value)}</td></tr>`).join('') + `</tbody></table></div></section>`;
  h += `<section class="card c6"><h2>AI의 판단 기록 <small>비중이 크게 바뀐 날 · 최근이 위</small></h2><div class="rows">` +
    X.decisions.slice(0, 12).map((x) => `<div class="row" style="grid-template-columns:70px 1fr;cursor:default"><div class="rk" style="font-size:11.5px">${esc(x.date.slice(2))}</div><div style="font-size:13.5px">${esc(x.text)}</div></div>`).join('') + `</div></section>`;
  h += `<section class="card c6"><h2>지금 들고 있는 것 <small>전략 비중으로 나눠 계산</small></h2><div class="rows">` +
    X.holdings.slice(0, 15).map((r) => { const o = S.byT[r[0]] || {}; return `<div class="row" ${S.byT[r[0]] ? `data-t="${esc(r[0])}"` : 'style="cursor:default"'}><div class="rk">${pc0(r[2])}</div><div class="nm"><b>${esc(ko(r[0], o.name))}</b><small>${esc(r[3].join(', '))}</small></div><div class="rt num">${usd(r[1])}</div></div>`; }).join('') +
    `</div>${(X.trades || []).length && X.trades[0].detail ? `<p class="note">최근 재조정: ${esc(X.trades[0].date)} · ${esc(X.trades[0].detail)}</p>` : ''}</section>`;
  if (X.long) {
    const Lg = X.long, ld = Lg.value - Lg.spy_value;
    h += `<section class="card"><h2>1997년부터 30년 재생 <small>시장 도구만 (종목 전략은 기록이 2024년부터라 제외) · 매일 $1,000</small></h2>
      <div class="kpis"><div class="kpi"><div class="l">넣은 돈</div><div class="v num">${usd(Lg.invested)}</div></div>
      <div class="kpi"><div class="l">AI 계좌</div><div class="v num">${usd(Lg.value)}</div><div class="s">최대 하락 ${pct(Lg.mdd, 0)}</div></div>
      <div class="kpi"><div class="l">매일 SPY만</div><div class="v num">${usd(Lg.spy_value)}</div></div>
      <div class="kpi"><div class="l">AI − SPY</div><div class="v num ${cls(ld)}">${ld >= 0 ? '+' : '−'}${usd(Math.abs(ld))}</div><div class="s">${pct(ld / Lg.spy_value, 0)}</div></div></div>
      <div style="margin-top:12px">${lineChart([{ v: Lg.line.map((x) => x[1]), color: '#8E8E93', w: 1.5, dash: true }, { v: Lg.line.map((x) => x[3]), color: '#1C1C1E', w: 1.6 }, { v: Lg.line.map((x) => x[2]), color: '#007AFF', w: 2.2 }], { h: 200 })}</div>
      ${legend([['#007AFF', 'AI 계좌'], ['#1C1C1E', '매일 SPY'], ['#8E8E93', '넣은 돈']])}
      <div class="tbl-wrap" style="margin-top:12px"><table><thead><tr><th>도구 (혼자 30년 들고 있었다면)</th><th class="r">연 수익률</th><th class="r">최대 하락</th></tr></thead><tbody>` +
      Lg.table.map((a) => `<tr><td>${esc(a.name)}</td><td class="r">${sp(a.cagr)}</td><td class="r ${a.mdd <= -0.9 ? 'down' : ''}">${pct(a.mdd, 0)}</td></tr>`).join('') + `</tbody></table></div>
      <p class="note">3배 레버리지·나스닥 3배·인버스는 30년 중 한 번 이상 −98% 이상 무너졌어요. 2000년·2008년 같은 긴 하락장에서 매일 재설정되는 레버리지는 회복이 거의 불가능해요.</p></section>`;
  }
  if (X.regime) {
    const g = X.regime;
    h += `<section class="card"><h2>AI가 보고 있는 지금 시장</h2><div class="kpis"><div class="kpi"><div class="l">VIX 공포지수</div><div class="v num">${g.vix.toFixed(1)}</div><div class="s">20 넘으면 불안</div></div>
      <div class="kpi"><div class="l">S&P 고점 대비</div><div class="v num">${pct(g.dd)}</div></div><div class="kpi"><div class="l">200일선 대비</div><div class="v">${sp(g.ma200)}</div></div>
      <div class="kpi"><div class="l">옵션 보험료(VIX − 실제 변동성)</div><div class="v num">${pct(g.vrp, 0)}</div><div class="s">높으면 옵션 사기 비쌈</div></div></div></section>`;
  }
  return h + `<p class="note" style="grid-column:1/-1">가상 투자예요. 세금은 빼고 계산했고, 과거 재생 구간은 반도체 급등장이 섞여 있어요.</p>`;
}
function vSim() {
  if (SIM.tab === 'agent') return vAgent();
  if (SIM.tab === 'paper') return vPaper();
  if (SIM.tab === 'top100') return vSim100();
  if (SIM.tab === 'rotate') return vRotate();
  if (!S.sim) return noData();
  const c = COMBOS.find((x) => x.id === SIM.combo); let w = c.w;
  const tot = Object.values(SIM.cw).reduce((a, b) => a + b, 0);
  if (!w) { w = {}; for (const k in SIM.cw) if (SIM.cw[k] > 0) w[k] = SIM.cw[k] / Math.max(tot, 1); }
  const s = Math.min((SIM.year - 2016) * 12, S.sim.months.length - 1);
  const R = simRun(w, s, SIM.amount, SIM.mode), B = simRun({ SPY: 1 }, s, SIM.amount, SIM.mode);
  const seg = (name, items, cur) => `<div class="seg">${items.map(([v, t]) => `<button data-sim="${name}" data-v="${v}" class="${String(cur) === String(v) ? 'on' : ''}">${esc(t)}</button>`).join('')}</div>`;
  let h = simTabs() + `<section class="card c5"><h2>조건</h2><div style="display:grid;gap:14px">
    <div><div class="note" style="margin:0 0 6px">조합</div>${seg('combo', COMBOS.map((x) => [x.id, x.label]), SIM.combo)}<p class="note">${esc(c.sub)}</p></div>`;
  if (!c.w) h += `<div style="display:grid;gap:8px">${ASSETS.map(([k, t]) => `<div style="display:flex;justify-content:space-between;align-items:center"><span>${esc(t)}</span><span class="seg"><button data-cw="${k}" data-d="-10">−</button><b class="num" style="min-width:44px;text-align:center">${SIM.cw[k]}%</b><button data-cw="${k}" data-d="10">+</button></span></div>`).join('')}<p class="note">합계 ${tot}% ${tot !== 100 ? '(100%로 맞춰서 계산)' : ''}</p></div>`;
  h += `<div><div class="note" style="margin:0 0 6px">시작 연도</div>${seg('year', Array.from({ length: 11 }, (_, i) => [2016 + i, String(2016 + i)]), SIM.year)}</div>
    <div><div class="note" style="margin:0 0 6px">투자 방식</div>${seg('mode', [['lump', '한 번에'], ['monthly', '매달']], SIM.mode)}</div>
    <div><div class="note" style="margin:0 0 6px">금액</div>${seg('amount', AMOUNTS[SIM.mode].map((a) => [a, won(a)]), SIM.amount)}</div></div></section>`;
  const diff = R.fin - B.fin;
  h += `<section class="card c7"><h2>결과 <small>${esc(S.sim.months[s])} ~ ${esc(S.sim.months[S.sim.months.length - 1])}, 원화 기준</small></h2>
    <div class="kpis"><div class="kpi"><div class="l">지금 평가금액</div><div class="v num">${won(R.fin)}</div><div class="s">넣은 돈 ${won(R.inv)}</div></div>
    <div class="kpi"><div class="l">수익률</div><div class="v">${sp(R.ret)}</div><div class="s">${R.cagr != null ? '연평균 ' + pct(R.cagr) : '매달 투자'}</div></div>
    <div class="kpi"><div class="l">가장 크게 빠졌을 때</div><div class="v num down">${pct(R.mdd)}</div><div class="s">월말 기준</div></div>
    <div class="kpi"><div class="l">SPY만 샀다면</div><div class="v num">${won(B.fin)}</div><div class="s ${cls(diff)}">${diff >= 0 ? '+' : '−'}${won(Math.abs(diff))}</div></div></div>
    <div style="margin-top:14px">${lineChart([{ v: R.path.map((p) => p.inv), color: '#8E8E93', w: 1.5, dash: true }, { v: B.path.map((p) => p.v), color: '#1C1C1E', w: 1.6 }, { v: R.path.map((p) => p.v), color: '#007AFF', w: 2.4, fill: true }], { h: 220 })}</div>
    ${legend([['#007AFF', c.label], ['#1C1C1E', 'SPY만'], ['#8E8E93', '넣은 돈']])}
    <p class="note">모멘텀은 분기마다 상위 종목으로 교체한 과거 모의투자예요. 세금·수수료 빼기 전, 과거 기록일 뿐 앞으로를 보장하지 않아요.</p></section>`;
  return h;
}

function vStats() {
  const d = S.daily; if (!d) return noData();
  let h = `<section class="card"><h2>이런 일이 생긴 뒤 SPY 대비 <small>10년 기록 + 이 시스템이 매일 쌓는 실시간 기록</small></h2><div class="tbl-wrap"><table><thead><tr><th>사건</th><th class="r">10년 건수</th><th class="r">20일 평균</th><th class="r">20일 이긴 비율</th><th class="r">60일 평균</th><th class="r">60일 이긴 비율</th><th class="r">실시간 건수</th><th class="r">실시간 20일</th></tr></thead><tbody>` +
    d.stats.map((s) => `<tr><td>${esc(s.ko)}</td><td class="r">${s.n.toLocaleString()}</td><td class="r">${sp(s.avg20)}</td><td class="r">${pc0(s.win20)}</td><td class="r">${sp(s.avg60)}</td><td class="r">${pc0(s.win60)}</td><td class="r">${s.live_n}</td><td class="r">${sp(s.live_avg20)}</td></tr>`).join('') +
    `</tbody></table></div><p class="note">가격 사건은 2016~2026, 뉴스 사건은 2026-04-29부터. "이긴 비율" 50%면 우연과 같아요.</p></section>`;
  h += `<section class="card c6"><h2>모멘텀 변화</h2><p>상위 50 진입: <b>${esc(d.entered.join(', ') || '없음')}</b></p><p>상위 50 이탈: <b>${esc(d.exited.join(', ') || '없음')}</b></p></section>`;
  h += `<section class="card c6"><h2>최근 10일 사건 <small>${d.events.length}건</small></h2><div class="rows">` +
    d.events.slice(0, 40).map((e) => `<div class="row" data-t="${esc(e.ticker)}"><div class="rk" style="font-size:11px">${esc(e.date.slice(5))}</div><div class="nm"><b>${esc(ko(e.ticker))}</b><small>${esc(e.ticker)} · ${esc(e.ko)}${e.detail ? ' · ' + esc(e.detail) : ''}</small></div><div></div></div>`).join('') + `</div></section>`;
  return h;
}

function vValue() {
  const X = S.vs, H = loadHold(), held = new Set(H.tickers);
  let h = `<section class="card c5"><h2>엔비디아형 후보란?</h2>
    <p style="margin:0 0 10px"><b>돈을 잘 벌고 빠르게 크는 회사가, 자기 과거보다 싸진 채로 크게 빠졌을 때</b>를 찾아요. 2019년·2022년 엔비디아가 그 뒤 크게 오르기 전 모습이 이랬어요.</p>
    <div class="rows">${[['자기자본이익률(ROE) 20% 이상', '돈을 잘 버는 회사'], ['최근 1년 순이익 20% 이상 증가', '빠르게 크는 회사'], ['PER이 자기 3년 중간값의 80% 이하', '자기 과거보다 싸짐'], ['52주 고점보다 25% 이상 하락', '크게 빠진 상태']].map(([a, b], i) => `<div class="row" style="cursor:default"><div class="rk">${i + 1}</div><div class="nm"><b>${a}</b><small>${b}</small></div><div></div></div>`).join('')}</div>
    <div class="banner" style="margin-top:10px">2016~2023년 분석에서 이런 조건일 때 그 뒤 3년 안에 2배 이상 꾸준히 오른 비율은 15~21%였어요(전체 평균 12%). <b>10번 중 8번은 그렇게 되지 않았어요.</b> 또 망하거나 지수에서 빠진 회사가 데이터에 적어서 실제보다 좋게 나왔을 수 있어요.</div>
    <p class="note">SEC 공시(순이익·자기자본·주식 수)로 매주 토요일 자동 계산해요. 그날까지 공시된 숫자만 써요.</p></section>`;
  if (!X) return h + `<section class="card c7"><div class="empty">토요일 AI 학습 때 첫 목록이 만들어져요.</div></section>`;
  const mark = (b) => (b ? '<span class="up">●</span>' : '<span class="mute">○</span>');
  const list = (rows, title, sub) => `<section class="card"><h2>${title} <small>${sub}</small></h2>` + (rows.length ? (isDesk()
    ? `<div class="tbl-wrap"><table><thead><tr><th>종목</th><th>업종</th><th class="r">ROE</th><th class="r">이익 증가</th><th class="r">PER</th><th class="r">3년 중간 PER</th><th class="r">고점 대비</th><th class="r">1년</th><th>조건</th><th>내 보유</th></tr></thead><tbody>` +
      rows.map((r) => `<tr data-t="${esc(r[0])}"><td><b>${esc(ko(r[0], r[1]))}</b> <span class="mute">${esc(r[0])}</span></td><td>${esc(r[2])}</td><td class="r">${pct(r[5], 0)}</td><td class="r">${sp(r[6], 0)}</td><td class="r">${r[7] != null ? r[7].toFixed(1) : '적자'}</td><td class="r">${r[8] != null ? r[8].toFixed(1) : '–'}</td><td class="r">${pct(r[10], 0)}</td><td class="r">${sp(r[11], 0)}</td><td>${r[4].map(mark).join(' ')}</td><td>${held.has(r[0]) ? '<span class="pill hot">보유</span>' : ''}</td></tr>`).join('') + `</tbody></table></div>`
    : `<div class="rows">` + rows.map((r) => `<div class="hold" data-t="${esc(r[0])}"><div><b>${esc(ko(r[0], r[1]))}</b> <small class="mute">${esc(r[0])} · ${esc(r[2])}</small></div><div class="num" style="text-align:right">${r[4].map(mark).join(' ')}</div>
      <div class="meta"><span class="pill">ROE ${pct(r[5], 0)}</span><span class="pill">이익 ${pct(r[6], 0)}</span><span class="pill">PER ${r[7] != null ? r[7].toFixed(0) : '적자'} (평소 ${r[8] != null ? r[8].toFixed(0) : '–'})</span><span class="pill">고점 대비 ${pct(r[10], 0)}</span>${held.has(r[0]) ? '<span class="pill hot">보유</span>' : ''}</div></div>`).join('') + `</div>`)
    : `<div class="empty">지금은 해당 종목이 없어요.</div>`) + `</section>`;
  const all4 = X.stocks.filter((r) => r[3] === 4), three = X.stocks.filter((r) => r[3] === 3);
  h += `<section class="card c7"><h2>지금 상황 <small>${esc(X.date)} 종가 · 계산 ${esc(X.made)}</small></h2><div class="kpis" style="grid-template-columns:repeat(3,1fr)">
    <div class="kpi"><div class="l">4개 조건 모두</div><div class="v num">${X.n_all}개</div></div>
    <div class="kpi"><div class="l">3개 조건</div><div class="v num">${X.n_three}개</div></div>
    <div class="kpi"><div class="l">검사한 종목</div><div class="v num">${X.n}개</div></div></div>
    <p class="note">● = 조건 충족 (순서: ROE · 이익 증가 · 자기 과거보다 쌈 · 크게 빠짐). 시장이 좋을 때는 크게 빠진 우량주가 드물어서 0개인 날이 많아요.</p></section>`;
  h += list(all4, '4개 조건 모두 맞는 종목', '엔비디아형 후보');
  h += list(three.slice(0, 30), '3개 조건 맞는 종목', '근접 후보 · 최대 30개');
  return h;
}
function noData() { return `<section class="card"><div class="empty">데이터를 아직 못 불러왔어요. 잠시 뒤 새로고침해 주세요.</div></section>`; }

/* ---------- detail ---------- */
async function detail(t) {
  const o = S.byT[t] || { ticker: t, name: '', sector: '' }; const p = S.predT[t];
  openDlg(`<h3>${esc(ko(t, o.name))} <small class="mute" style="font-size:14px">${esc(t)} · ${esc(o.name)}</small></h3><p class="mute" style="margin:0 0 12px">${esc(o.sector)} ${o.sub_industry ? '· ' + esc(o.sub_industry) : ''}</p><div id="dchart" class="empty">차트 불러오는 중</div>
    <div class="kpis" style="grid-template-columns:repeat(3,1fr);margin-top:12px">
    <div class="kpi"><div class="l">오늘</div><div class="v" style="font-size:19px">${sp(todayChg(t))}</div></div>
    <div class="kpi"><div class="l">모멘텀 순위</div><div class="v num" style="font-size:19px">${o.rank ? Math.round(o.rank) : '–'}</div></div>
    <div class="kpi"><div class="l">고점 대비</div><div class="v num" style="font-size:19px">${pct(o.off_high)}</div></div>
    <div class="kpi"><div class="l">6개월</div><div class="v" style="font-size:19px">${sp(o.r6m)}</div></div>
    <div class="kpi"><div class="l">12개월(1달 제외)</div><div class="v" style="font-size:19px">${sp(o.r12m_skip1m)}</div></div>
    <div class="kpi"><div class="l">AI 60일</div><div class="v num" style="font-size:19px">${p ? pc0(p.p60) : '–'}</div></div></div>
    <p class="note">30일 뉴스 호재 ${o.good_30d ?? 0}건 · 악재 ${o.bad_30d ?? 0}건 · 오늘: ${esc(o.news_today || '–')} ${o.flag ? '· ' + esc(o.flag) : ''}</p>
    <div class="dlg-actions"><a class="btn ghost" href="https://finance.yahoo.com/quote/${encodeURIComponent(t.replace('-', '.'))}/news" target="_blank" rel="noopener">뉴스 보기</a><button class="btn" data-act="close">닫기</button></div>`);
  const c = await closes(); const el = document.getElementById('dchart'); if (!el) return;
  if (!c || !c.c[t]) { el.textContent = '차트 데이터 없음'; return; }
  const norm = (a) => { const b = a.find((x) => x != null); return a.map((x) => (x == null ? null : (x / b) * 100)); };
  el.className = ''; el.innerHTML = lineChart([{ v: norm(c.c.SPY || []), color: '#1C1C1E', w: 1.5 }, { v: norm(c.c[t]), color: '#007AFF', w: 2.2 }], { h: 170, base: 100 }) +
    legend([['#007AFF', ko(t)], ['#1C1C1E', 'SPY']]) + `<p class="note">${esc(c.dates[0])} ~ ${esc(c.dates[c.dates.length - 1])}, 시작 = 100</p>`;
}

/* ---------- settings ---------- */
function settings() {
  const H = loadHold();
  openDlg(`<h3>보유 종목</h3><p class="note" style="margin:0 0 12px">이 브라우저에만 저장돼요. 저장소나 홈페이지에는 올라가지 않아요. 컴퓨터와 휴대폰에서 각각 한 번씩 넣어 주세요.</p>
    <input type="text" id="hold-in" placeholder="예: AAPL, MSFT, NVDA" value="${esc(H.tickers.join(', '))}">
    <div class="dlg-actions"><button class="btn ghost" data-act="close">취소</button><button class="btn" data-act="save-hold">저장</button></div>`);
}
function openDlg(html) { const d = document.getElementById('dlg'); document.getElementById('dlg-body').innerHTML = html; if (!d.open) d.showModal(); }
function closeDlg() { const d = document.getElementById('dlg'); if (d.open) d.close(); }

/* ---------- routing / events ---------- */
const VIEWS = { value: vValue, home: vHome, momentum: vMomentum, ai: vAI, sim: vSim, stats: vStats };
function route() { const r = location.hash.slice(1); return VIEWS[r] ? r : 'home'; }
function render() {
  const r = route();
  const nav = (id) => NAV.map(([k, t, i]) => `<a href="#${k}" class="${k === r ? 'on' : ''}"><span class="ico">${i}</span><span>${t}</span></a>`).join('');
  document.getElementById('nav-side').innerHTML = nav(); document.getElementById('nav-tab').innerHTML = nav();
  document.getElementById('title').textContent = NAV.find((n) => n[0] === r)[1];
  const y = scrollY; document.getElementById('view').innerHTML = VIEWS[r](); if (render.keep) scrollTo(0, y); render.keep = false;
  const q = document.getElementById('q');
  if (q) q.addEventListener('input', () => { S.q = q.value; const pos = q.selectionStart; render.keep = true; render(); const n = document.getElementById('q'); n.focus(); n.setSelectionRange(pos, pos); });
}
document.addEventListener('click', (e) => {
  const a = e.target.closest('[data-act],[data-t],[data-sort],[data-mom],[data-sim],[data-cw]'); if (!a) return;
  if (a.dataset.act) {
    e.preventDefault();
    const act = a.dataset.act;
    if (act === 'settings') settings();
    else if (act === 'close') closeDlg();
    else if (act === 'refresh') load().then(render);
    else if (act === 'save-hold') {
      const v = document.getElementById('hold-in').value.toUpperCase().split(/[\s,]+/).map((x) => x.replace('.', '-').trim()).filter(Boolean);
      saveHold({ tickers: [...new Set(v)].slice(0, 30), plan: '' }); closeDlg(); render();
    } else if (act === 'install' && window._bip) { window._bip.prompt(); }
    return;
  }
  if (a.dataset.sort) { const k = a.dataset.sort; S.sort = { key: k, dir: S.sort.key === k ? -S.sort.dir : (k === 'rank' || k === 'ticker' || k === 'sector' ? 1 : -1) }; render.keep = true; render(); return; }
  if (a.dataset.mom) { S.momN = +a.dataset.mom; render.keep = true; render(); return; }
  if (a.dataset.sim === 'rotNK') { const [n, k] = a.dataset.v.split('_').map(Number); SIM.rotN = n; SIM.rotK = k; render.keep = true; render(); return; }
  if (a.dataset.sim) { const k = a.dataset.sim, v = a.dataset.v; SIM[k] = k === 'combo' || k === 'mode' || k === 'tab' || k === 'sort100' || k === 'paperSort' ? v : +v; if (k === 'mode') SIM.amount = AMOUNTS[v][1]; render.keep = true; render(); return; }
  if (a.dataset.cw) { const k = a.dataset.cw; SIM.cw[k] = Math.max(0, Math.min(100, SIM.cw[k] + +a.dataset.d)); render.keep = true; render(); return; }
  if (a.dataset.t) detail(a.dataset.t);
});
document.getElementById('dlg').addEventListener('click', (e) => { if (e.target.id === 'dlg') closeDlg(); });
addEventListener('hashchange', () => { render(); scrollTo(0, 0); });
let lastDesk = isDesk(); addEventListener('resize', () => { if (isDesk() !== lastDesk) { lastDesk = isDesk(); render(); } });
addEventListener('beforeinstallprompt', (e) => { e.preventDefault(); window._bip = e; const b = document.getElementById('install-side'); b.hidden = false; b.dataset.act = 'install'; });
if ('serviceWorker' in navigator) navigator.serviceWorker.register('sw.js').catch(() => {});
load().then(render);
setInterval(() => { if (document.visibilityState === 'visible') load().then(() => { render.keep = true; render(); }); }, 5 * 60 * 1000);
