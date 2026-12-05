(() => {
  const $=id=>document.getElementById(id);
  let notebooks=[], active=null, questions=[], editingEntry=null, confirmAction=null, detailRequest=0;
  const text=(tag,value,cls)=>{const e=document.createElement(tag);e.textContent=value;if(cls)e.className=cls;return e;};
  const plain=value=>new DOMParser().parseFromString(String(value||'').replace(/<br\s*\/?\s*>/gi,'\n'), 'text/html').body.textContent || '';
  async function api(url, options={}) {
    const response=await fetch(url,options); const result=await response.json().catch(()=>({}));
    if(!response.ok) throw new Error(result.detail || 'Something went wrong. Please try again.'); return result;
  }
  const json=(method,data)=>({method,headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});
  function notify(message){$('nb-message').textContent=message;}
  function confirmDialog(title, description, action) {
    $('nb-confirm-title').textContent=title; $('nb-confirm-text').textContent=description; $('nb-confirm-error').textContent=''; confirmAction=action; $('nb-confirm').showModal();
  }
  function renderNotebooks() {
    const grid=$('nb-grid'), query=$('nb-search').value.trim().toLowerCase(); grid.replaceChildren();
    $('nb-total').textContent=notebooks.length; $('nb-saved').textContent=notebooks.reduce((sum,n)=>sum+Number(n.question_count||0),0);
    const visible=notebooks.filter(n=>n.name.toLowerCase().includes(query));
    if(!visible.length){const empty=document.createElement('div');empty.className='nb-empty';empty.append(text('strong',query?'No notebooks found':'Your first notebook starts here'),text('p',query?'Try another search.':'Create a notebook, then save questions from Practice.'));if(!query){const btn=text('button','+ Create notebook','nb-primary');btn.type='button';btn.addEventListener('click',()=>openEditor());empty.append(btn);}grid.append(empty);return;}
    visible.forEach(n=>{
      const button=document.createElement('button');button.type='button';button.className='nb-card';
      const icon=document.createElement('span');icon.className='nb-card-icon';icon.style.setProperty('--nb-accent',/^#[0-9a-f]{6}$/i.test(n.color)?n.color:'#21866b');
      icon.innerHTML='<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 4.5h12a2 2 0 0 1 2 2V20H7a2 2 0 0 1-2-2zM5 17a2 2 0 0 1 2-2h12M9 8h6" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>';
      const arrow=text('span','↗','nb-card-arrow'); const name=text('strong',n.name); const count=text('span',`${n.question_count||0} saved ${Number(n.question_count)===1?'question':'questions'}`,'nb-card-count');
      button.append(icon,arrow,name,count);button.addEventListener('click',()=>openNotebook(n));grid.append(button);
    });
  }
  async function loadNotebooks() {
    try {const data=await api('/api/notebooks/');notebooks=data.notebooks||[];renderNotebooks();}
    catch(e){$('nb-grid').replaceChildren(text('p',e.message,'nb-error'));}
  }
  function openEditor(n=null){
    $('nb-editor-title').textContent=n?'Edit notebook':'New notebook';$('nb-name').value=n?.name||'';$('nb-editor-error').textContent='';
    const colour=document.querySelector(`input[name="nb-colour"][value="${n?.color||'#21866b'}"]`) || document.querySelector('input[name="nb-colour"]'); colour.checked=true;
    $('nb-editor').dataset.id=n?.id||''; $('nb-editor').showModal(); $('nb-name').focus();
  }
  $('nb-create').addEventListener('click',()=>openEditor());
  $('nb-editor-form').addEventListener('submit',async event=>{
    event.preventDefault();const id=$('nb-editor').dataset.id, name=$('nb-name').value.trim();if(!name){$('nb-editor-error').textContent='Please enter a notebook name.';return;}
    const button=event.submitter;button.disabled=true;
    try {const result=await api(id?`/api/notebooks/${id}`:'/api/notebooks/',json(id?'PATCH':'POST',{name,color:document.querySelector('input[name="nb-colour"]:checked').value}));$('nb-editor').close();await loadNotebooks();if(id&&active){active={...active,...result};$('nb-detail-name').textContent=active.name;}notify(id?'Notebook updated.':'Notebook created.');}
    catch(e){$('nb-editor-error').textContent=e.message;}finally{button.disabled=false;}
  });
  async function openNotebook(n){
    active=n;const request=++detailRequest;$('nb-library').hidden=true;$('nb-overview').hidden=true;$('nb-detail').hidden=false;$('nb-detail-name').textContent=n.name;$('nb-detail-count').textContent='Loading saved questions…';$('nb-question-search').value='';$('nb-subject-filter').value='all';$('nb-question-list').replaceChildren();notify('');
    try {const data=await api(`/api/notebooks/${n.id}/questions`);if(request!==detailRequest)return;questions=data.questions||[];renderQuestions();}
    catch(e){if(request===detailRequest){$('nb-detail-count').textContent='Could not load questions.';$('nb-question-list').replaceChildren(text('p',e.message,'nb-error'));}}
  }
  function renderQuestions() {
    if(!active)return;const list=$('nb-question-list'),query=$('nb-question-search').value.trim().toLowerCase(),subject=$('nb-subject-filter').value;
    list.replaceChildren();$('nb-detail-count').textContent=`${questions.length} saved ${questions.length===1?'question':'questions'}`;
    const visible=questions.filter(q=>(subject==='all'||(q.subject||'').toLowerCase()===subject)&&[plain(q.question_text),q.chapter,q.note,...(q.tags||[])].join(' ').toLowerCase().includes(query));
    if(!visible.length){const empty=document.createElement('div');empty.className='nb-empty';empty.append(text('strong',questions.length?'No matching questions':'Nothing saved here yet'),text('p',questions.length?'Try a different search or subject.':'Use the bookmark button while practising to save a question.'));if(!questions.length){const link=text('a','Go to practice →','nb-primary');link.href='/#subjects';empty.append(link);}list.append(empty);return;}
    visible.forEach(q=>{
      const card=document.createElement('article');card.className='nb-question';
      const meta=document.createElement('div');meta.className='nb-question-meta';[q.subject, q.year?`NEET ${q.year}`:'',...(q.tags||[])].filter(Boolean).forEach(v=>meta.append(text('span',v)));card.append(meta);
      const content=text('div',plain(q.question_text).replace(/\\\\/g,'\\'),'nb-question-text');card.append(content);
      if(q.image_url){const img=document.createElement('img');img.className='nb-question-image';img.src=q.image_url;img.alt='Question figure';card.append(img);}
      if(q.note){const note=document.createElement('div');note.className='nb-note';note.append(text('strong','YOUR NOTE'),text('p',q.note));card.append(note);}
      const actions=document.createElement('div');actions.className='nb-question-actions';
      const practice=text('a','Practise question →');practice.href='/practice/'+encodeURIComponent(q.chapter)+'?q='+encodeURIComponent(q.global_index);actions.append(practice);
      const edit=text('button',q.note?'Edit note':'Add note');edit.type='button';edit.addEventListener('click',()=>{editingEntry=q;$('nb-note-text').value=q.note||'';$('nb-note-tags').value=(q.tags||[]).join(', ');$('nb-note-error').textContent='';$('nb-note-dialog').showModal();});actions.append(edit);
      const remove=text('button','Remove','nb-danger');remove.type='button';remove.addEventListener('click',()=>confirmDialog('Remove saved question?','This removes the question from this notebook.',async()=>{await api(`/api/notebooks/${active.id}/questions/${encodeURIComponent(q.id)}`,{method:'DELETE'});questions=questions.filter(item=>item.id!==q.id);renderQuestions();await loadNotebooks();notify('Question removed from this notebook.');}));actions.append(remove);card.append(actions);list.append(card);
    });
    if(window.MathJax&&MathJax.typesetPromise)MathJax.typesetPromise([list]).catch(()=>{});
  }
  $('nb-note-form').addEventListener('submit',async event=>{
    event.preventDefault();if(!active||!editingEntry)return;const button=event.submitter;button.disabled=true;
    const note=$('nb-note-text').value.trim(), tags=$('nb-note-tags').value.split(',').map(t=>t.trim()).filter(Boolean);
    try {await api(`/api/notebooks/${active.id}/questions/${encodeURIComponent(editingEntry.id)}`,json('PATCH',{note,tags}));editingEntry.note=note;editingEntry.tags=tags;$('nb-note-dialog').close();renderQuestions();notify('Note saved.');}
    catch(e){$('nb-note-error').textContent=e.message;}finally{button.disabled=false;}
  });
  $('nb-confirm-action').addEventListener('click',async event=>{if(!confirmAction)return;event.currentTarget.disabled=true;try{await confirmAction();$('nb-confirm').close();confirmAction=null;}catch(e){$('nb-confirm-error').textContent=e.message;}finally{event.currentTarget.disabled=false;}});
  $('nb-delete').addEventListener('click',()=>{if(active)confirmDialog('Delete this notebook?',`“${active.name}” and its saved entries will be removed. The original questions will remain in Practice.`,async()=>{await api(`/api/notebooks/${active.id}`,{method:'DELETE'});back();await loadNotebooks();notify('Notebook deleted.');});});
  $('nb-rename').addEventListener('click',()=>active&&openEditor(active));
  function back(){detailRequest++;active=null;questions=[];$('nb-detail').hidden=true;$('nb-library').hidden=false;$('nb-overview').hidden=false;}
  $('nb-back').addEventListener('click',back);$('nb-search').addEventListener('input',renderNotebooks);$('nb-question-search').addEventListener('input',renderQuestions);$('nb-subject-filter').addEventListener('change',renderQuestions);
  document.querySelectorAll('[data-close]').forEach(button=>button.addEventListener('click',()=>$(button.dataset.close).close()));
  loadNotebooks();
})();
