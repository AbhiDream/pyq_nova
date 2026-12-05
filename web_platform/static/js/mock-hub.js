(() => {
  const $ = id => document.getElementById(id);
  let subject = 'physics', chapters = [], selected = new Map(), loading = true;
  let customTime = false;
  const title = s => s.charAt(0).toUpperCase() + s.slice(1);
  const key = c => `${c.subject}\u0000${c.slug}`;
  function showPanel(panel) {
    document.querySelectorAll('.mh-choice').forEach(b => { const on=b.dataset.panel===panel; b.classList.toggle('active',on); b.setAttribute('aria-pressed',String(on)); });
    $('mh-custom').hidden=panel!=='custom'; $('mh-papers').hidden=panel!=='papers';
  }
  document.querySelectorAll('.mh-choice').forEach(b=>b.addEventListener('click',()=>showPanel(b.dataset.panel)));
  function updateSummary() {
    const count=Number($('mh-count').value), duration=Number($('mh-duration').value);
    const valid=Number.isInteger(count)&&count>=1&&count<=180&&Number.isInteger(duration)&&duration>=5&&duration<=240;
    $('mh-picked').textContent=selected.size ? `${selected.size} ${selected.size===1?'chapter':'chapters'} selected` : 'No chapters selected';
    $('mh-summary').textContent=selected.size ? `${selected.size} ${selected.size===1?'chapter':'chapters'} · ${count || '—'} questions · ${duration || '—'} minutes` : 'Pick at least one chapter to get started.';
    $('mh-start').disabled=loading||!selected.size||!valid;
  }
  function render() {
    const container=$('mh-chapters'); container.replaceChildren();
    const query=$('mh-search').value.trim().toLowerCase();
    const list=chapters.filter(c=>c.subject===subject&&c.name.toLowerCase().includes(query));
    $('mh-pick-all').textContent=`Select all in ${title(subject)}`;
    if(!list.length) {container.textContent=loading?'Loading chapters…':'No chapters found.'; updateSummary(); return;}
    list.forEach(c=>{
      const label=document.createElement('label'); label.className='mh-chapter';
      const input=document.createElement('input'); input.type='checkbox'; input.checked=selected.has(key(c));
      const name=document.createElement('span'); name.textContent=c.name;
      const count=document.createElement('small'); count.textContent=`${c.count} questions`;
      input.addEventListener('change',()=>{if(input.checked)selected.set(key(c),c);else selected.delete(key(c));updateSummary();});
      label.append(input,name,count); container.appendChild(label);
    });
    updateSummary();
  }
  document.querySelectorAll('[data-subject]').forEach(b=>b.addEventListener('click',()=>{
    subject=b.dataset.subject; $('mh-search').value='';
    document.querySelectorAll('[data-subject]').forEach(x=>{const on=x===b;x.classList.toggle('active',on);x.setAttribute('aria-pressed',String(on));});render();
  }));
  $('mh-search').addEventListener('input',render);
  $('mh-pick-all').addEventListener('click',()=>{
    const list=chapters.filter(c=>c.subject===subject), all=list.every(c=>selected.has(key(c)));
    list.forEach(c=>all?selected.delete(key(c)):selected.set(key(c),c)); render();
  });
  function countChanged() {
    const value=Number($('mh-count').value), suggested=Math.min(240,Math.max(5,Math.round(value*2.5)));
    $('mh-suggested').textContent=suggested;
    if(!customTime && value>0) $('mh-duration').value=suggested;
    document.querySelectorAll('[data-count]').forEach(b=>b.classList.toggle('active',Number(b.dataset.count)===value)); updateSummary();
  }
  document.querySelectorAll('[data-count]').forEach(b=>b.addEventListener('click',()=>{$('mh-count').value=b.dataset.count;countChanged();}));
  $('mh-count').addEventListener('input',countChanged);
  $('mh-duration').addEventListener('input',()=>{customTime=true;updateSummary();});
  $('mh-start').addEventListener('click',async()=>{
    const button=$('mh-start'), error=$('mh-error'); button.disabled=true; button.textContent='Preparing test…'; error.hidden=true;
    try {
      const response=await fetch('/api/mock-tests/custom',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({chapters:[...selected.values()].map(c=>({subject:c.subject,chapter:c.slug})),count:Number($('mh-count').value),duration:Number($('mh-duration').value)})});
      const data=await response.json(); if(!response.ok) throw new Error(data.detail || 'Could not create test.');
      sessionStorage.removeItem('pyqnova_attempt_custom');
      sessionStorage.setItem('pyqnova_custom_mock',JSON.stringify(data)); location.href='/mock-tests/custom/run';
    } catch(e) {error.textContent=e.message || 'Could not create test. Please try again.';error.hidden=false;button.textContent='Start test →';updateSummary();}
  });
  Promise.allSettled(['physics','chemistry','biology'].map(async s=>{const r=await fetch('/api/chapters/'+s);if(!r.ok)throw new Error();const data=await r.json();return data.chapters.map(c=>({...c,subject:s}));})).then(results=>{
    chapters=results.flatMap(r=>r.status==='fulfilled'?r.value:[]); loading=false;
    if(results.some(r=>r.status==='rejected')) {$('mh-error').textContent='Some chapters could not be loaded. Refresh to try again.';$('mh-error').hidden=false;}
    render();
  });
})();
