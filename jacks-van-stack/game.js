'use strict';
const portrait=window.matchMedia && window.matchMedia('(max-width: 800px) and (orientation: portrait)').matches;
const W=10,H=12,S=50,canvas=document.querySelector('#game'),ctx=canvas.getContext('2d');
canvas.width=W*S;canvas.height=H*S;document.documentElement.style.setProperty('--ratio',W/H);
const $=s=>document.querySelector(s), overlay=$('#overlay');
const crest=new Image(), interior=new Image();
crest.src='assets/whites-crest.jpg'; interior.src='assets/whites-container-interior.jpg';
crest.onload=()=>{draw();drawNext()}; interior.onload=()=>draw();
const types=[
 {name:'Fridge freezer',kind:'fridge',kg:80,w:1,h:3,cells:[[0,0],[0,1],[0,2]]},
 {name:'Washing machine',kind:'washer',kg:70,w:2,h:2,cells:[[0,0],[1,0],[0,1],[1,1]]},
 {name:'Three-seater sofa',kind:'sofa',kg:60,w:3,h:2,cells:[[0,0],[1,0],[2,0],[0,1],[1,1],[2,1]]},
 {name:'Packing box',kind:'box',kg:10,w:1,h:1,cells:[[0,0]]},
 {name:'Packing crate',kind:'crate',kg:20,w:2,h:1,cells:[[0,0],[1,0]]},
 {name:'Whites storage container',kind:'container',kg:2200,w:3,h:1,cells:[[0,0],[1,0],[2,0]]},
 {name:'Whites mini container',kind:'mini',kg:1000,w:2,h:1,cells:[[0,0],[1,0]]},
 {name:'Corner sofa',kind:'corner',kg:90,w:2,h:2,cells:[[0,0],[0,1],[1,1]]},
 {name:'Tall wardrobe',kind:'wardrobe',kg:50,w:1,h:2,cells:[[0,0],[0,1]]},
 {name:'Chest of drawers',kind:'chest',kg:35,w:2,h:1,cells:[[0,0],[1,0]]}
];
const SITE='https://jacks-van-stack.selectmesa512.chatgpt.site/',LOCK_DELAY=450,MAX_LOCK_RESETS=12,CLEAR_TIME=340,HEAVY_SPEEDUP=.92,MIN_DROP=80;
// heavyStacks: how many times this game heavier cargo was put on lighter cargo. Each one makes the game 8% quicker.
let heavyStacks=0,crushed=null;
let lockTime=0,lockResets=0,clearing=null,bits=[],startBest=0,downHeld=false,stopLower=()=>{};
const calm=window.matchMedia&&window.matchMedia('(prefers-reduced-motion: reduce)').matches;
let objects=[],active=null,next=null,score=0,loads=0,level=1,best=0,mode='ready',last=0,dropTime=0,bag=[],muted=false,audio,toastTimer;
try{best=+localStorage.getItem('whitesBest')||0}catch{}
const rect=(c,x,y,w,h,fill,stroke,r=4)=>{c.beginPath();r=Math.max(0,Math.min(r,w/2,h/2));c.moveTo(x+r,y);c.lineTo(x+w-r,y);c.quadraticCurveTo(x+w,y,x+w,y+r);c.lineTo(x+w,y+h-r);c.quadraticCurveTo(x+w,y+h,x+w-r,y+h);c.lineTo(x+r,y+h);c.quadraticCurveTo(x,y+h,x,y+h-r);c.lineTo(x,y+r);c.quadraticCurveTo(x,y,x+r,y);c.closePath();if(fill){c.fillStyle=fill;c.fill()}if(stroke){c.strokeStyle=stroke;c.lineWidth=1.5;c.stroke()}};
const line=(c,x,y,x2,y2,color,width=1)=>{c.strokeStyle=color;c.lineWidth=width;c.beginPath();c.moveTo(x,y);c.lineTo(x2,y2);c.stroke()};
const circ=(c,x,y,r,fill,stroke)=>{c.beginPath();c.arc(x,y,r,0,Math.PI*2);c.fillStyle=fill;c.fill();if(stroke){c.strokeStyle=stroke;c.lineWidth=2;c.stroke()}};
function text(c,txt,x,y,size,color,weight=800){c.fillStyle=color;c.font=weight+' '+size+'px system-ui';c.textAlign='center';c.textBaseline='middle';c.fillText(txt,x,y)}
function cargo(c,t,s){
 const w=t.w*s,h=t.h*s,k=t.kind,g=2;
 c.save();c.beginPath();for(const [x,y] of t.cells)c.rect(x*s,y*s,s,s);c.clip();
 if(k==='fridge'){rect(c,g,g,w-4,h-4,'#d7e1e3','#6d8794',5);rect(c,5,5,w-10,h*.32-4,'#f1f5f4');rect(c,5,h*.32+3,w-10,h*.68-8,'#cbdadd');line(c,5,h*.32,w-5,h*.32,'#78909a',2);rect(c,w-13,16,4,17,'#576d79');rect(c,w-13,h*.32+11,4,27,'#576d79');line(c,8,9,8,h-9,'#fff',2)}
 else if(k==='washer'){rect(c,g,g,w-4,h-4,'#dbe5e8','#8296a2',5);rect(c,6,6,w-12,14,'#b9c8cc');rect(c,10,10,22,6,'#edf2f4');circ(c,w-16,13,4,'#405c6c');circ(c,w/2,h*.58,h*.31,'#8a9ca4','#dfe9ec');circ(c,w/2,h*.58,h*.23,'#223c4c','#536f7e');c.beginPath();c.arc(w/2,h*.58,h*.15,3.5,5.9);c.strokeStyle='#8db3c2';c.lineWidth=3;c.stroke();}
 else if(k==='sofa'||k==='corner'){const base=k==='sofa'?'#325d99':'#b94f70',light=k==='sofa'?'#6a9cdb':'#e792ad';if(k==='sofa'){rect(c,2,3,w-4,h-6,base,'#17375e',9);rect(c,7,7,w-14,h*.4,light,'#3b6395',8);for(let i=0;i<3;i++)rect(c,15+i*(w-30)/3,h*.47,(w-30)/3-2,h*.44,'#5185c3','#284c79',6);rect(c,4,h*.43,13,h*.49,'#8bb6ed','#456e9d',5);rect(c,w-17,h*.43,13,h*.49,'#8bb6ed','#456e9d',5)}else{rect(c,2,2,s-4,h-4,base,'#78314c',6);rect(c,2,s+2,w-4,s-4,base,'#78314c',6);rect(c,6,6,s-12,s-9,light,'#9c3f60');rect(c,7,s+6,s-14,s-12,light,'#9c3f60');rect(c,s+3,s+6,s-9,s-12,light,'#9c3f60');}}
 else if(k==='box'||k==='crate'){rect(c,g,g,w-4,h-4,'#cba36b','#81643e');rect(c,5,5,w-10,h-10,'#d6b482','#bd955e',2);rect(c,w*.43,3,w*.14,h-6,'#a77b45',null,0);line(c,5,h*.22,w-5,h*.22,'#edc998',2);if(k==='crate'){for(let i=10;i<w;i+=16)line(c,i,6,i,h-6,'#9c7446',1.5);rect(c,8,8,w-16,h-16,null,'#86603a',1)}else{rect(c,7,h-18,14,10,'#f1deaf',null,1);line(c,10,h-15,18,h-15,'#8d795f');line(c,10,h-12,18,h-12,'#8d795f')}}
 else if(k==='container'||k==='mini'){rect(c,g,g,w-4,h-4,'#466657','#233b30',4);for(let i=8;i<w-5;i+=9){line(c,i,5,i,h-5,'#2c483d',2);line(c,i+2,5,i+2,h-5,'#6c9180')};rect(c,5,5,w-10,h-10,null,'#233b30',1);rect(c,8,h/2-15,w-16,30,'#f4f5ef',null,2);if(crest.complete&&crest.naturalWidth){const cw=crest.naturalWidth,ch=crest.naturalHeight;c.drawImage(crest,0,ch*.13,cw,ch*.66,10,h/2-14,35,28)}else{text(c,'W',26,h/2,18,'#243f33',950)}const tx=45+(w-54)/2;text(c,'WHITES',tx,h/2-7,k==='mini'?10:17,'#172a25',950);text(c,'STORAGE',tx,h/2+2,k==='mini'?6:8,'#263b33',850);for(const x of [5,w-9]){rect(c,x,5,4,4,'#a9b5ad',null,1);rect(c,x,h-9,4,4,'#a9b5ad',null,1)}}
 else {const wardrobe=k==='wardrobe';rect(c,2,2,w-4,h-4,wardrobe?'#7754a7':'#c57c27',wardrobe?'#443164':'#82501c',4);rect(c,6,6,w-12,h-12,wardrobe?'#ad8cd6':'#eaae55',wardrobe?'#62488a':'#9c641f',1);if(wardrobe){line(c,w/2,8,w/2,h-8,'#62488a');rect(c,w/2-5,h/2,2,14,'#44382c');rect(c,w/2+3,h/2,2,14,'#44382c')}else{for(let i=1;i<4;i++)line(c,7,4+i*(h-8)/4,w-7,4+i*(h-8)/4,'#76583b');for(let i=0;i<4;i++)rect(c,w/2-6,7+i*(h-8)/4,12,2,'#4f4332',null,1)}}
 c.restore();
}
function dims(p){return p.rot%2?[p.t.h,p.t.w]:[p.t.w,p.t.h]}
function cells(p){return p.t.cells.map(([x,y])=>{for(let i=0;i<p.rot;i++){const ww=i%2?p.t.h:p.t.w,hh=i%2?p.t.w:p.t.h;[x,y]=[hh-1-y,x]}return [p.x+x,p.y+y]})}
function drawPiece(c,p,s=S,ghost=false,tooHeavy=false){const [w,h]=dims(p);c.save();c.translate(p.x*s,p.y*s);if(ghost){c.globalAlpha=tooHeavy?.95:.3;for(const [x,y] of cells({...p,x:0,y:0})){rect(c,x*s+4,y*s+4,s-8,s-8,tooHeavy?'#e0483b55':null,tooHeavy?'#ff6a5c':'#f7d77a',3);if(tooHeavy)text(c,'!',(x+.5)*s,(y+.5)*s,s*.6,'#ffd9d4',950)}c.restore();return}
 if(p.rot===1){c.translate(w*s,0);c.rotate(Math.PI/2)}else if(p.rot===2){c.translate(w*s,h*s);c.rotate(Math.PI)}else if(p.rot===3){c.translate(0,h*s);c.rotate(-Math.PI/2)}
 c.scale(s/S,s/S);cargo(c,p.t,S);c.restore();
 // Weight tag stays upright, in the piece's lowest right-hand cell.
 const [tx,ty]=cells(p).reduce((a,b)=>b[1]>a[1]||(b[1]===a[1]&&b[0]>a[0])?b:a),k=s/S;
 c.save();c.translate((tx+1)*s,(ty+1)*s);c.scale(k,k);rect(c,-42,-19,40,17,'#101b17e6',null,4);text(c,weight(p.t),-22,-10,14,'#fff',850);c.restore()}
function supply(){if(!bag.length){bag=[0,1,2,3,3,4,5,6,7,8,9];for(let i=bag.length-1;i>0;i--){const j=Math.floor(Math.random()*(i+1));[bag[i],bag[j]]=[bag[j],bag[i]]}}return types[bag.pop()]}
function occupied(skip){const m=new Set;for(const p of objects)if(p!==skip)for(const [x,y] of cells(p))m.add(x+','+y);return m}
function valid(p,skip){const m=occupied(skip);return cells(p).every(([x,y])=>x>=0&&x<W&&y>=0&&y<H&&!m.has(x+','+y))}
function spawn(){const t=next||supply();next=supply();active={t,rot:0,x:Math.floor((W-t.w)/2),y:0};lockTime=lockResets=0;if(!valid(active)){active=null;end();}drawNext()}
const weight=t=>t.kg>=1000?t.kg/1000+'t':t.kg+'kg';
function lighterBelow(p){const mine=cells(p);return objects.filter(o=>o!==p&&o.t.kg<p.t.kg&&cells(o).some(([x,y])=>mine.some(([a,b])=>a===x&&b===y-1)))}
function dropInterval(){return Math.max(MIN_DROP,Math.max(120,950-(level-1)*95)*HEAVY_SPEEDUP**heavyStacks)}
function landY(){if(!active)return 0;let p={...active};while(valid({...p,y:p.y+1}))p.y++;return p.y}
function updateStats(){$('#speed').textContent='Speed ×'+(950/dropInterval()).toFixed(1);if(score>best){best=score;try{localStorage.setItem('whitesBest',best)}catch{}}for(const [k,v] of Object.entries({score,level,loads,best}))document.querySelectorAll('[data-stat="'+k+'"]').forEach(e=>e.textContent=v.toLocaleString());$('#goal').textContent='Complete '+(level*4)+' load rows';$('#shipment').textContent=loads+' / '+level*4+' rows dispatched';$('#progress').style.width=(loads-(level-1)*4)*25+'%'}
function announce(s,warn=false){$('#toast').textContent=s;$('#toast').classList.toggle('warn',warn);$('#toast').classList.add('show');clearTimeout(toastTimer);toastTimer=setTimeout(()=>$('#toast').classList.remove('show'),1500)}
function tone(freq,d=.06){if(muted)return;try{audio=audio||new (window.AudioContext||window.webkitAudioContext)();if(audio.state==='suspended')audio.resume().catch(()=>{});const o=audio.createOscillator(),g=audio.createGain();o.type='triangle';o.frequency.setValueAtTime(freq,audio.currentTime);g.gain.setValueAtTime(.045,audio.currentTime);g.gain.exponentialRampToValueAtTime(.001,audio.currentTime+d);o.connect(g);g.connect(audio.destination);o.start();o.stop(audio.currentTime+d)}catch{}}
function fullRows(){const m=occupied(),full=[];for(let y=0;y<H;y++)if(Array.from({length:W},(_,x)=>m.has(x+','+y)).every(Boolean))full.push(y);return full}
// Rows flash for CLEAR_TIME before they leave; settling cargo can then complete more rows in the same dispatch.
function beginClear(rows,total){clearing={rows,total,time:0};tone(440+total*60,.1);if(!calm){const van=$('.rear-van');van.classList.remove('shake');void van.offsetWidth;van.classList.add('shake')}}
function finishClear(){
 const {rows}=clearing,total=clearing.total+rows.length;clearing=null;
 const hit=p=>cells(p).some(([,y])=>rows.includes(y));
 if(!calm)for(const p of objects.filter(hit))for(const [x,y] of cells(p))for(let i=0;i<4;i++)bits.push({x:(x+Math.random())*S,y:(y+Math.random())*S,vx:(Math.random()-.5)*320,vy:-80-Math.random()*260,r:4+Math.random()*7,life:.7,color:['#d6b482','#d7edce','#f7d77a','#f4f5ef'][i]});
 objects=objects.filter(p=>!hit(p));
 let moved=true;while(moved){moved=false;objects.sort((a,b)=>b.y-a.y);for(const p of objects)while(valid({...p,y:p.y+1},p)){p.y++;moved=true}}
 const more=fullRows();if(more.length){beginClear(more,total);return}
 const points=total*140+(total>1?total*50:0),old=level;loads+=total;score+=points;level=1+Math.floor(loads/4);
 announce(level>old?'LEVEL '+level+'!':(total>1?total+' LOADS':'LOAD')+' DISPATCHED! +'+points);
 tone(660,.13);setTimeout(()=>tone(880,.13),110);
 const v=$('#dispatchVan');v.style.top=Math.max(0,(rows[rows.length-1]+1)/H*100-17)+'%';v.classList.remove('go');void v.offsetWidth;v.classList.add('go');
 updateStats();spawn();
}
function lock(){if(!active)return;const under=lighterBelow(active);objects.push(active);score+=10;active=null;stopLower();downHeld=true;dropTime=0;if(under.length){heavyStacks++;crushed={pieces:under,time:0};announce('TOO HEAVY! SPEED UP',true);tone(150,.25);setTimeout(()=>tone(110,.3),120)}else tone(90,.07);updateStats();const rows=fullRows();if(rows.length)beginClear(rows,0);else spawn()}
// A move while resting restarts the grace period, up to a limit so cargo cannot be held up forever.
function nudged(){if(lockResets<MAX_LOCK_RESETS){lockResets++;lockTime=0}}
function action(a,held=false){if(mode!=='playing'||!active)return;let p={...active};if(a==='left'||a==='right'){p.x+=a==='left'?-1:1;if(valid(p)){active=p;nudged();tone(180,.03)}}else if(a==='rotate'){p.rot=(p.rot+1)%4;for(const shift of [0,-1,1,-2,2]){if(valid({...p,x:p.x+shift})){active={...p,x:p.x+shift};nudged();tone(300,.045);break}}}else if(a==='down'){p.y++;if(valid(p)){active=p;lockTime=0;score++;updateStats()}else if(!held)lock();dropTime=0}else if(a==='drop'){const y=landY();score+=(y-active.y)*2;active.y=y;lock()}draw()}
function drawNext(){if(!next)return;$('#nextName').innerHTML='<span class="nm">'+next.name+'</span> <b>'+weight(next)+'</b>';for(const sel of ['#next']){const a=$(sel),c=a.getContext('2d');c.clearRect(0,0,a.width,a.height);const s=Math.min((a.width-10)/next.w,(a.height-8)/next.h,44);c.save();c.translate((a.width-next.w*s)/2,(a.height-next.h*s)/2);drawPiece(c,{t:next,rot:0,x:0,y:0},s);c.restore()}}
function draw(){ctx.fillStyle='#152631';ctx.fillRect(0,0,W*S,H*S);for(let y=0;y<H;y++)for(let x=0;x<W;x++){ctx.fillStyle=(x+y)%2?'#1b303b':'#1d333e';ctx.fillRect(x*S+1,y*S+1,S-2,S-2)}if(interior.complete&&interior.naturalWidth){ctx.save();ctx.globalAlpha=.16;ctx.drawImage(interior,0,0,W*S,H*S);ctx.restore()}for(let x=1;x<W;x++)line(ctx,x*S,0,x*S,H*S,'#4a5b55',.5);for(let y=1;y<H;y++)line(ctx,0,y*S,W*S,y*S,'#344754',.5);line(ctx,0,H*S-2,W*S,H*S-2,'#c0a16b',4);for(const p of objects)drawPiece(ctx,p);if(active){const y=landY(),spot={...active,y};if(y!==active.y)drawPiece(ctx,spot,S,true,lighterBelow(spot).length>0);drawPiece(ctx,active)}
 if(crushed){ctx.save();ctx.globalAlpha=.65*(1-Math.min(1,crushed.time/700));ctx.fillStyle='#ff3b2b';for(const p of crushed.pieces)if(objects.includes(p))for(const [x,y] of cells(p))ctx.fillRect(x*S,y*S,S,S);ctx.restore()}
 if(clearing){ctx.save();ctx.globalAlpha=calm?.6:.35+.6*Math.abs(Math.sin(clearing.time/CLEAR_TIME*Math.PI*1.5));ctx.fillStyle='#f4ffe9';for(const y of clearing.rows)ctx.fillRect(0,y*S,W*S,S);ctx.restore()}
 for(const b of bits){ctx.save();ctx.globalAlpha=Math.min(1,b.life*2);ctx.fillStyle=b.color;ctx.fillRect(b.x,b.y,b.r,b.r);ctx.restore()}}
function show(title,body,button){overlay.classList.remove('ready');$('#overlayTitle').innerHTML=title;$('#overlayText').textContent=body;$('#play').textContent=button;$('#overActions').hidden=mode!=='over';$('#share').textContent='Challenge a friend';overlay.hidden=false}
let shutterTimer=null;
function start(){
 if(mode==='opening')return;
 clearTimeout(shutterTimer);objects=[];clearing=null;bits=[];heavyStacks=0;crushed=null;startBest=best;downHeld=false;active=null;bag=[];next=types[5];score=loads=0;level=1;dropTime=0;mode='opening';overlay.hidden=true;$('#pause').textContent='Pause';updateStats();draw();drawNext();
 const shutter=$('#shutter');shutter.classList.add('reset');shutter.classList.remove('open');void shutter.offsetHeight;shutter.classList.remove('reset');
 requestAnimationFrame(()=>{shutter.classList.add('open');tone(107,.22);setTimeout(()=>tone(139,.22),230);setTimeout(()=>tone(176,.23),470);
 shutterTimer=setTimeout(()=>{if(mode!=='opening')return;mode='playing';dropTime=0;spawn();updateStats();tone(440,.10);draw();if(document.hidden)pause()},1100);
 });
}
function end(){
 mode='over';$('#pause').textContent='Pause';const record=score>startBest;
 show(record?'New record!':'Van is full!','You scored '+score.toLocaleString()+' and dispatched '+loads+(loads===1?' load.':' loads.')+(record?'':' Your best is '+best.toLocaleString()+'.')+(heavyStacks?' Heavy on light: '+heavyStacks+'.':''),'Try again');
 // Ignore taps meant for the game that land just as this appears.
 overlay.classList.add('settling');setTimeout(()=>overlay.classList.remove('settling'),600);tone(110,.3);
}
async function share(){
 const url=/^https?:$/.test(location.protocol)?location.origin+location.pathname:SITE,msg='I scored '+score.toLocaleString()+' on Jack’s Van Stack. Can you beat me?',btn=$('#share');
 if(navigator.share){try{await navigator.share({title:'Jack’s Van Stack',text:msg,url});return}catch(e){if(e.name==='AbortError')return}}
 try{await navigator.clipboard.writeText(msg+' '+url);btn.textContent='Copied, now paste it'}catch{window.prompt('Copy this challenge:',msg+' '+url)}
}
$('#share').addEventListener('click',share);
function pause(){if(mode==='playing'){mode='paused';$('#pause').textContent='Resume';show('Taking a break?','Your cargo is safe. Resume when you’re ready.','Resume')}else if(mode==='paused'){mode='playing';overlay.hidden=true;$('#pause').textContent='Pause';dropTime=0}}
$('#play').addEventListener('click',()=>mode==='paused'?pause():start());$('#pause').addEventListener('click',pause);
$('#sound').addEventListener('click',()=>{muted=!muted;$('.sound-state').textContent=muted?' off':' on';$('#sound').setAttribute('aria-pressed',String(!muted));if(!muted)tone(440,.08)});
// Drop focus after a mouse or touch click so Space goes back to dropping cargo. Keyboard clicks (detail 0) keep focus.
document.addEventListener('click',e=>{const b=e.target.closest('button');if(b&&e.detail>0)b.blur()});
const keymap={ArrowLeft:'left',ArrowRight:'right',ArrowUp:'rotate',ArrowDown:'down',' ':'drop',a:'left',d:'right',w:'rotate',s:'down'};
document.addEventListener('keydown',e=>{if(e.target.tagName==='BUTTON'&&e.key===' ')return;const k=e.key.length===1?e.key.toLowerCase():e.key;if(k==='p'||k==='Escape'){e.preventDefault();if(!e.repeat)pause();return}if(keymap[k]){e.preventDefault();const down=keymap[k]==='down';if(down&&!e.repeat)downHeld=false;if(down&&e.repeat&&downHeld)return;if(!e.repeat||!['rotate','drop'].includes(keymap[k]))action(keymap[k],e.repeat)}});
for(const b of document.querySelectorAll('[data-act]')){
 let timer,repeat,lastPress=0;
 const stop=()=>{clearTimeout(timer);clearInterval(repeat)};
 if(b.dataset.act==='down')stopLower=stop;
 const press=e=>{if(e.cancelable)e.preventDefault();stop();lastPress=Date.now();const a=b.dataset.act,locked=objects.length;action(a);if(a==='down'&&(clearing||objects.length!==locked))return;if(['left','right','down'].includes(a))timer=setTimeout(()=>repeat=setInterval(()=>action(a,true),90),230)};
 if(window.PointerEvent){
 b.addEventListener('pointerdown',e=>{try{if(b.setPointerCapture)b.setPointerCapture(e.pointerId)}catch(_){}press(e)});
 ['pointerup','pointercancel','lostpointercapture'].forEach(k=>b.addEventListener(k,stop));
 }else{
 b.addEventListener('touchstart',press,{passive:false});b.addEventListener('touchend',stop);b.addEventListener('touchcancel',stop);b.addEventListener('mousedown',e=>{if(Date.now()-lastPress>500)press(e)});document.addEventListener('mouseup',stop)
 }
 b.addEventListener('click',e=>{if(e.detail===0)action(b.dataset.act)});
}
let touch=null;
function swipeStart(x,y){if(mode==='playing')touch={x,y}}
function swipeEnd(x,y){if(!touch)return;let dx=x-touch.x,dy=y-touch.y;touch=null;if(Math.abs(dx)<12&&Math.abs(dy)<12)action('rotate');else if(Math.abs(dy)>Math.abs(dx)&&dy>20)action('drop');else if(Math.abs(dx)>20){const n=Math.min(5,Math.max(1,Math.round(Math.abs(dx)/(canvas.clientWidth/W))));for(let i=0;i<n;i++)action(dx>0?'right':'left')}}
if(window.PointerEvent){
 canvas.addEventListener('pointerdown',e=>{swipeStart(e.clientX,e.clientY);try{if(canvas.setPointerCapture)canvas.setPointerCapture(e.pointerId)}catch(_){}});
 canvas.addEventListener('pointerup',e=>swipeEnd(e.clientX,e.clientY));canvas.addEventListener('pointercancel',()=>touch=null);
}else{
 canvas.addEventListener('touchstart',e=>{if(e.cancelable)e.preventDefault();const t=e.changedTouches[0];swipeStart(t.clientX,t.clientY)},{passive:false});
 canvas.addEventListener('touchend',e=>{if(e.cancelable)e.preventDefault();const t=e.changedTouches[0];swipeEnd(t.clientX,t.clientY)},{passive:false});canvas.addEventListener('touchcancel',()=>touch=null);
}
document.addEventListener('visibilitychange',()=>{if(document.hidden&&mode==='playing')pause()});
function loop(now){const dt=Math.min(100,now-last||0);last=now;if(mode==='playing'){
 if(clearing){clearing.time+=dt;if(clearing.time>=CLEAR_TIME)finishClear();draw()}
 else if(active){
  if(valid({...active,y:active.y+1})){dropTime+=dt;if(dropTime>=dropInterval()){dropTime=0;lockTime=0;active.y++;draw()}}
  else{dropTime=0;lockTime+=dt;if(lockTime>=LOCK_DELAY){lock();draw()}}
 }}
 if(crushed&&mode!=='paused'){crushed.time+=dt;if(crushed.time>700)crushed=null;draw()}
 if(bits.length&&mode!=='paused'){const t=dt/1000;for(const b of bits){b.x+=b.vx*t;b.y+=b.vy*t;b.vy+=900*t;b.life-=t}bits=bits.filter(b=>b.life>0);draw()}
 requestAnimationFrame(loop)}
next=types[5];drawNext();updateStats();draw();requestAnimationFrame(loop);
