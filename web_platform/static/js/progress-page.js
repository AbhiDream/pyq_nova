(() => {
  const $ = id => document.getElementById(id);
  const canvas = $('pg-canvas');
  const ctx = canvas.getContext('2d');
  const colours = {
    mint: {background:'#d9efe0', ink:'#193b2d', accent:'#258260'},
    lavender: {background:'#e8e1f7', ink:'#322851', accent:'#7860ae'},
    peach: {background:'#f7e2d4', ink:'#55342a', accent:'#bc7251'},
    blue: {background:'#dceafa', ink:'#263d59', accent:'#5889ba'}
  };
  let summary = null, dates = [];
  const fmt = date => date.toLocaleDateString('en-IN', {day:'numeric', month:'short', timeZone:'UTC'});
  function dateList(today) {
    const end = new Date(today + 'T00:00:00Z');
    return Array.from({length:7}, (_, i) => new Date(end.getTime() - (6-i)*86400000));
  }
  const iso = date => date.toISOString().slice(0, 10);
  function roundRect(x, y, w, h, r, fill) {
    ctx.fillStyle = fill; ctx.beginPath(); ctx.roundRect(x,y,w,h,r); ctx.fill();
  }
  function draw() {
    if (!summary) return;
    const colour = colours[document.querySelector('input[name="pg-colour"]:checked').value];
    const showName = $('pg-show-name').checked, showStats = $('pg-show-stats').checked, showBars = $('pg-show-bars').checked;
    const name = (window.progressFirstName || 'Student').slice(0, 18);
    const weekCount = dates.reduce((sum, date) => sum + (summary.byDay[iso(date)]?.answered || 0), 0);
    ctx.fillStyle = colour.background; ctx.fillRect(0,0,720,900);
    ctx.fillStyle = colour.ink; ctx.textAlign='left'; ctx.font='700 28px sans-serif'; ctx.fillText('PYQ NOVA',48,70);
    ctx.textAlign='right'; ctx.font='500 20px sans-serif'; ctx.fillText(`${fmt(dates[0])} — ${fmt(dates[6])}`,672,70);
    ctx.textAlign='left'; ctx.font='700 23px sans-serif'; ctx.fillStyle=colour.accent; ctx.fillText('MY PRACTICE, MY PROGRESS',48,155);
    ctx.fillStyle=colour.ink; ctx.font='700 58px sans-serif'; ctx.fillText(showName ? `${name}’s progress` : 'My progress',48,225,624);
    ctx.font='400 25px sans-serif'; ctx.fillText('Small steps. Real progress.',50,270);
    roundRect(48,315,624,230,28,'rgba(255,255,255,.62)');
    ctx.fillStyle=colour.accent; ctx.font='700 18px sans-serif'; ctx.fillText('LATEST ANSWERS · LAST 7 DAYS',76,362);
    ctx.fillStyle=colour.ink;
    if (showStats) {
      ctx.font='700 96px sans-serif'; ctx.fillText(String(weekCount),76,445,550);
      ctx.font='500 24px sans-serif'; ctx.fillText(weekCount === 1 ? 'question saved' : 'questions saved',80,490,500);
    } else {
      ctx.font='700 44px sans-serif'; ctx.fillText('Keep showing up.',76,440,560);
    }
    if (showStats) {
      ctx.font='700 20px sans-serif'; ctx.fillText('ALL-TIME ANSWERS',50,600);
      ctx.font='700 39px sans-serif'; ctx.fillText(String(summary.answered),50,653); ctx.fillText(String(summary.correct),265,653);
      ctx.fillText(summary.answered ? `${Math.round(summary.correct/summary.answered*100)}%` : '—',480,653);
      ctx.font='400 18px sans-serif'; ctx.fillText('answered',50,682); ctx.fillText('correct',265,682); ctx.fillText('accuracy',480,682);
    }
    if (showBars) {
      const max = Math.max(1,...dates.map(d=>summary.byDay[iso(d)]?.answered || 0));
      const top = showStats ? 716 : 600;
      dates.forEach((date,i) => {
        const value=summary.byDay[iso(date)]?.answered || 0, height= value ? Math.max(8,value/max*72) : 5;
        const x=54+i*88;
        roundRect(x,top+72-height,52,height,5,value ? colour.accent : 'rgba(25,55,40,.15)');
        ctx.fillStyle=colour.ink; ctx.font='500 16px sans-serif'; ctx.textAlign='center';
        ctx.fillText(date.toLocaleDateString('en-IN',{weekday:'short',timeZone:'UTC'}),x+26,top+98);
      });
    }
    ctx.textAlign='left'; ctx.fillStyle=colour.ink; ctx.font='600 19px sans-serif'; ctx.fillText('Practice with PYQ Nova',48,862);
    ctx.textAlign='right'; ctx.font='400 18px sans-serif'; ctx.fillText('pyq-nova.vercel.app',672,862);
    ctx.textAlign='left';
  }
  function render() {
    $('pg-total').textContent=summary.answered.toLocaleString('en-IN');
    $('pg-correct').textContent=summary.correct.toLocaleString('en-IN');
    $('pg-accuracy').textContent=summary.answered ? `${Math.round(summary.correct/summary.answered*100)}%` : '—';
    $('pg-date-range').textContent=`${fmt(dates[0])} – ${fmt(dates[6])}`;
    $('pg-week-count').textContent=dates.reduce((n,d)=>n+(summary.byDay[iso(d)]?.answered || 0),0);
    const max=Math.max(1,...dates.map(d=>summary.byDay[iso(d)]?.answered || 0));
    const bars=$('pg-bars'); bars.replaceChildren();
    dates.forEach(date=>{
      const count=summary.byDay[iso(date)]?.answered || 0;
      const item=document.createElement('div'); item.className='pg-bar-item'; item.setAttribute('aria-label',`${fmt(date)}: ${count} answers`);
      const number=document.createElement('span'); number.className='pg-bar-number'; number.textContent=count;
      const track=document.createElement('div'); track.className='pg-bar-track';
      const fill=document.createElement('div'); fill.className='pg-bar-fill'; fill.style.height=(count ? Math.max(8,count/max*100) : 2)+'%'; track.appendChild(fill);
      const day=document.createElement('span'); day.className='pg-bar-day'; day.textContent=date.toLocaleDateString('en-IN',{weekday:'short',timeZone:'UTC'});
      item.append(number,track,day); bars.appendChild(item);
    });
    draw();
  }
  const getBlob = () => new Promise(resolve => canvas.toBlob(resolve,'image/png'));
  async function saveCard() {
    const blob=await getBlob(); if (!blob) { $('pg-status').textContent='Could not create the image. Please try again.'; return; }
    const link=document.createElement('a'); link.href=URL.createObjectURL(blob); link.download='pyqnova-progress.png'; link.click();
    setTimeout(()=>URL.revokeObjectURL(link.href), 30000); $('pg-status').textContent='Your card is ready to save.';
  }
  $('pg-save').addEventListener('click', saveCard);
  $('pg-share-button').addEventListener('click', async () => {
    const blob=await getBlob(); if (!blob) { $('pg-status').textContent='Could not create the image. Please try again.'; return; }
    const file=new File([blob],'pyqnova-progress.png',{type:'image/png'});
    if (!navigator.share || !navigator.canShare || !navigator.canShare({files:[file]})) { $('pg-status').textContent='Sharing is not available here. Save the card and share it from your device.'; return; }
    try { await navigator.share({files:[file],title:'My PYQ Nova progress'}); }
    catch (e) { if (e.name !== 'AbortError') $('pg-status').textContent='Could not share. Try saving the card instead.'; }
  });
  document.querySelectorAll('.pg-options input').forEach(input=>input.addEventListener('change',draw));
  fetch('/api/progress/summary').then(r=>{if(!r.ok) throw new Error();return r.json();}).then(data=>{
    summary={...data, byDay:Object.fromEntries(data.days.map(day=>[day.date,day]))}; dates=dateList(data.today); render();
    $('pg-save').disabled=false; $('pg-share-button').disabled=false;
  }).catch(()=>{ $('pg-error').hidden=false; $('pg-status').textContent='Card unavailable until your progress loads.'; });
})();
