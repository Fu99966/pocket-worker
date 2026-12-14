// The studio is rendered into a 254 x 108 pixel grid. All motion uses native pixel steps.
(()=>{
 const el=document.querySelector('#studio'), w=254,h=108;
 const c=el.getContext('2d'), still=document.createElement('canvas');
 still.width=w; still.height=h;
 let ctx=still.getContext('2d');
 function r(x,y,a,b,col){ctx.fillStyle=col;ctx.fillRect(Math.round(x),Math.round(y),a,b)}
 function shape(pts,col){
   const ys=pts.map(p=>p[1]);
   for(let y=Math.min(...ys); y<Math.max(...ys); y++){
     const nodes=[];
     for(let i=0;i<pts.length;i++){
       const [x1,y1]=pts[i],[x2,y2]=pts[(i+1)%pts.length];
       if((y1<=y&&y2>y)||(y1>y&&y2<=y))nodes.push(Math.round(x1+(y+.5-y1)*(x2-x1)/(y2-y1)));
     }
     nodes.sort((a,b)=>a-b);
     for(let k=0;k+1<nodes.length;k+=2)r(nodes[k],y,nodes[k+1]-nodes[k],1,col);
   }
 }
 function ball(x,y,rad,col){for(let i=-rad+1;i<rad;i++){let q=Math.round(Math.sqrt(rad*rad-i*i));r(x-q,y+i,2*q,1,col)}}
 const ink='#392842',line='#563653',peach='#f9ac78',light='#ffda97',cream='#fff2d2',orange='#ff9b40',fur='#ffb451',shade='#e56734';
 let seed=618;function rnd(n){seed=(seed*16807)%2147483647;return Math.floor(n*seed/2147483647)}
 const sky=ctx.createLinearGradient(0,0,0,91);
 for (const [t,v] of [[0,'#aba0ea'],[.34,'#efb7dc'],[.62,'#ffc8b2'],[.84,'#ffe4b0'],[1,'#ffb091']])sky.addColorStop(t,v);
 r(0,0,w,h,sky);
 function clouds(x,y,n){
   for(let i=0;i<n;i++){
     const xx=x+i*5,hh=2+rnd(4)+Math.floor(Math.sin(Math.PI*i/n)*5);
     r(xx,y-hh,11,hh,'#ffdcce');r(xx,y-hh+2,9,hh-2,'#fac0d3')
   }
   r(x-8,y,n*5+20,1,'#ffe1c8');r(x-12,y+3,10,1,'#ffe1d4');r(x+6,y+3,19,1,'#ffd1c1')
 }
 clouds(24,32,6);clouds(152,39,6);clouds(209,22,10);clouds(83,51,7);clouds(3,56,7);
 for(let i=0;i<65;i++)r(rnd(w),rnd(45),1,1,'#ffffffba');
 ball(91,27,12,'#ffcfbca1');ball(91,27,10,'#fff6c9');ball(95,23,9,'#e3b2dc');
 // Pale mountains and three parallax-like layers of city blocks.
 for(let x=0;x<w;x+=3){
  const y=62+Math.round(4*Math.sin(x/17)+3*Math.sin(x/7))+rnd(2);
  r(x,y,3,34,'#e29dba')
 }
 for(let j=0;j<3;j++){
   let x=0;
   while(x<w){
     const width=7+rnd(11),y=53+j*10+rnd(19),col=['#ca8fb9','#9a78ab','#725e96'][j];
     if(rnd(3)===1){r(x+2,y-4,width-5,5,col);r(x+4,y-9,1,7,col);r(x+4,y-10,1,1,'#fff3b8')}
     r(x,y,width,98-y,col);r(x,y,2,98-y,'#f0a6b455');
     for(let a=x+3;a<x+width-1;a+=4)for(let b=y+3;b<92;b+=5)
       r(a,b,2,2,rnd(3)?['#df9bb6','#b18bba','#8974ae'][j]:['#ffcb9f','#ffd09b','#ffdb9f'][j]);
     x+=width+1
   }
 }
 // Broadcast tower.
 r(72,31,1,15,'#92649b');r(72,30,1,1,cream);r(71,36,3,2,'#ae729d');r(71,41,3,10,'#965e8d');
 r(68,43,9,4,'#885a8c');r(68,44,9,1,'#fabe97');
 shape([[70,47],[74,47],[79,72],[75,72],[72,57],[69,72],[65,72]],'#93638e');r(68,56,9,2,'#956088');
 // Window mullions, reflected light and curtains.
 r(196,0,5,83,'#806397');r(195,0,1,83,'#ffe0af');r(200,0,2,83,'#725387');
 r(235,0,19,85,'#664878');r(235,0,2,85,'#ffd2b2');r(240,0,2,85,'#ae78a3');
 shape([[222,0],[254,0],[254,84],[232,84],[236,54],[239,39],[230,22]],'#775287');
 shape([[213,0],[231,0],[237,32],[242,43],[236,42],[225,26]],'#936299');
 shape([[210,0],[218,0],[228,24],[238,42],[234,42],[217,16]],'#b97ba9');
 shape([[240,0],[246,0],[247,41],[244,42]],'#936499');
 shape([[236,44],[241,44],[237,84],[226,84]],'#b277a3');
 r(233,41,15,5,line);r(234,42,13,2,peach);r(235,45,2,6,light);
 r(45,81,209,6,'#6f4b7a');r(45,81,209,1,'#ffd4ac');
 // Desk and chair.
 r(25,86,229,22,ink);r(25,88,229,16,'#d78867');r(25,88,229,3,'#f2b07a');r(25,104,229,2,'#ffbf85');
 for(let i=0;i<105;i++)r(35+rnd(220),91+rnd(12),2+rnd(12),1,rnd(2)?'#bb6a6055':'#ffc19880');
 r(95,60,38,28,ink);r(99,57,30,5,ink);r(97,62,34,24,'#865573');r(99,60,28,4,'#b6647d');r(97,65,3,19,'#d77b85');
 r(91,90,68,5,'#ad5d59');r(134,94,77,4,'#b36058');
 // Striped curling tail.
 for(const [x,y,d] of [[112,84,7],[105,85,6],[98,85,6],[92,82,6],[89,76,6],[90,70,6]])ball(x,y,d,ink)
 for(const [x,y,d] of [[112,84,5],[105,85,4],[98,85,4],[92,82,4],[89,76,4],[90,70,4]])ball(x,y,d,orange)
 r(95,82,3,6,shade);r(85,75,8,3,shade);ball(90,70,4,cream);
 // Seated orange tabby with socks.
 shape([[111,65],[143,65],[149,76],[151,89],[145,93],[108,93],[103,89],[104,77]],ink);
 shape([[113,66],[141,66],[147,78],[149,88],[144,91],[109,91],[105,88],[106,77]],orange);
 r(106,81,7,3,shade);r(108,75,8,3,shade);r(110,87,5,3,shade);
 shape([[121,72],[141,70],[146,81],[149,90],[117,90],[117,82]],cream);
 // Calico head in three-quarter view.
 function head(color,p){
   shape(p.map(([x,y])=>[x+98,y+26]),color)
 }
 head(ink,[[6,26],[6,6],[8,6],[8,3],[14,3],[24,11],[37,11],[47,2],[52,2],[55,6],[55,27],[59,31],[59,41],[55,46],[46,50],[19,50],[9,47],[3,42],[3,32]]);
 head(fur,[[8,27],[8,7],[10,7],[10,5],[13,5],[23,13],[38,13],[48,4],[51,4],[53,7],[53,27],[57,32],[57,40],[54,44],[45,48],[19,48],[10,45],[5,41],[5,33]]);
 head(orange,[[8,27],[10,10],[18,19],[39,17],[50,10],[53,30],[55,39],[49,45],[18,46],[8,40]]);
 head('#eb7449',[[11,10],[21,18],[11,24]]);head('#ffb0a0',[[12,14],[18,18],[12,22]]);
 head('#ea774b',[[43,17],[50,9],[51,22]]);head('#ffb395',[[46,17],[50,13],[50,20]]);
 r(121,40,3,5,shade);r(128,39,4,9,shade);r(136,40,3,5,shade);
 r(106,54,6,3,shade);r(104,59,7,2,shade);r(147,52,4,3,shade);
 head(cream,[[8,38],[12,35],[20,34],[27,30],[32,25],[36,25],[40,31],[50,34],[56,37],[54,42],[48,46],[42,48],[19,48],[10,44]]);
 r(114,61,7,3,'#f68b70');r(145,61,6,3,'#f68b70');
 r(130,60,5,2,ink);r(131,62,3,2,ink);r(132,64,1,2,ink);r(128,65,4,2,ink);r(133,65,4,2,ink);
 r(126,63,2,3,ink);r(137,63,2,3,ink);
 r(99,61,10,1,ink);r(101,65,9,1,ink);r(152,62,8,1,ink);r(152,66,6,1,ink);
 r(117,75,25,3,'#55518a');r(128,77,5,5,ink);r(129,78,3,3,'#ffd963');
 // Book stack and tea.
 for (const [x,y,len,col] of [[42,92,28,'#745692'],[46,86,27,'#df7666'],[44,80,25,'#5e8b99']]){
   r(x,y,len,7,ink);r(x+1,y+1,len-2,5,col);r(x+6,y+2,len-7,3,cream);r(x+4,y+1,1,5,light)
 }
 r(71,95,20,2,'#b66556');r(67,82,8,9,ink);r(69,84,5,5,'#fbd6bc');r(70,85,3,3,'#a7645c');
 r(72,79,15,15,ink);r(74,94,11,2,ink);r(74,81,11,12,'#fff0c7');r(74,81,11,2,'#a75a45');r(82,84,3,9,'#efae87');
 r(76,86,2,3,'#d97064');r(79,86,2,3,'#d97064');r(77,88,3,2,'#d97064');r(78,90,1,1,'#d97064');
 // Keyboard and cable.
 shape([[141,86],[173,86],[178,96],[135,96]],ink);
 shape([[143,87],[171,87],[174,94],[138,94]],'#c7afd5');
 for(let x=143;x<170;x+=4){r(x,88,3,2,'#765889');r(x-1,91,3,2,'#72517e')}
 r(150,91,12,2,'#ffebcd');r(182,91,30,2,ink);r(209,93,9,2,ink);
 // CRT on the desk with a tiny pixel paw emblem.
 r(176,84,29,10,ink);r(179,84,23,8,'#82648d');r(181,87,19,2,'#5f4971');
 shape([[168,45],[198,45],[202,49],[205,82],[202,87],[171,87],[168,84],[164,49]],ink);
 shape([[169,47],[197,47],[200,50],[203,81],[201,85],[172,85],[170,82],[166,50]],'#dfb7b6');
 shape([[169,47],[197,47],[200,50],[201,64],[173,64]],'#ffe1bd');
 shape([[177,49],[205,49],[209,53],[212,83],[208,87],[181,87],[177,84],[174,53]],ink);
 shape([[178,51],[204,51],[207,54],[210,82],[207,85],[182,85],[179,83],[176,54]],'#a987b0');
 r(179,51,26,2,'#efd0cd');r(181,83,27,2,'#82648e');
 for(let x=183;x<201;x+=3)r(x,55,1,5,'#785881');
 for(let x=185;x<204;x+=3)r(x,78,1,4,'#79537d');
 ball(193,71,4,cream);r(188,70,10,3,cream);r(187,66,2,3,cream);r(190,63,2,4,cream);r(194,63,2,4,cream);r(197,66,2,3,cream);
 r(174,79,2,2,'#8cffb4');
 // A small houseplant.
 r(217,94,28,3,'#af615d');
 for(const [x,y,b] of [[215,61,-1],[223,54,-1],[233,55,1],[242,62,1],[216,71,-1],[238,70,1]]){
   shape([[228,81],[x-5*b,y+6],[x,y],[x+4*b,y+9],[231,81]],ink);
   shape([[229,80],[x-3*b,y+6],[x,y+3],[x+2*b,y+9],[230,79]],b===1?'#519481':'#73b38c');
   r(x,y+5,2,3,'#aade91')
 }
 r(218,77,22,7,ink);r(220,84,18,10,ink);r(222,93,14,3,ink);r(220,79,18,3,'#ffbd82');
 r(222,84,14,8,'#eb8454');r(222,92,12,2,'#d2694e');r(223,84,3,7,'#ffc080');r(233,84,3,8,'#bc5952');
 ctx=c;
 function sparkle(x,y,n){r(x,y-n,1,2*n+1,'#fffce2');r(x-n,y,2*n+1,1,'#fffce2')}
 let last=-1;
 const motion=matchMedia('(prefers-reduced-motion: reduce)');
 function draw(){
  if(document.hidden||!el.clientWidth)return;
  const m=el.dataset.mood||'idle',t=motion.matches?0:Math.floor(performance.now()/170);
  if(last===m+t)return;last=m+t;
  ctx.drawImage(still,0,0);
  [[61,18],[111,13],[155,22],[182,11],[21,46],[190,35],[37,66]].forEach(([x,y],i)=>sparkle(x,y,1+((t+i*6)%13<4?1:0)));
  for(let j=0;j<2;j++)for(let k=0;k<4;k++)r(76+6*j+Math.round(Math.sin((t/3)+k+j)),76-k*2,1,2,'#fff5e2');
  for(let x of [121,142]){
    if(t%27===23 || m==='offline')r(x-1,57,6,2,ink);
    else{r(x,53,4,7,ink);r(x,53,2,2,'#fffbef')}
  }
  for(const [x,y] of [[121,83],[141,82]]){
    let a=y-((m==='work'?t:Math.floor(t/3))%2===(x===121?0:1)?2:0);
    r(x,a+2,16,8,ink);r(x+3,a,10,12,ink);r(x+2,a+3,12,6,cream);r(x+4,a+2,8,8,cream);
    r(x+6,a+7,1,3,'#e5a475');r(x+10,a+7,1,3,'#e5a475')
  }
  const b=t%14<7?0:1;
  ctx.save();ctx.translate(157,16+b);
  r(3,0,20,19,ink);r(0,3,26,13,ink);r(3,16,7,5,ink);r(3,21,4,2,ink);
  r(4,2,18,15,cream);r(2,4,22,11,cream);r(5,16,3,3,cream);
  if(m==='work'){for(let i=0;i<3;i++)r(6+i*6,9-(t%3===i?2:0),3,3,'#664a8e')}
  else if(m==='idle'){for(let i=0;i<3;i++)r(7+i*2,8+i*2,3,3,'#238961');for(let i=0;i<5;i++)r(11+i*2,12-i*2,3,3,'#238961')}
  else if(m==='demo'){r(7,6,5,5,shade);r(14,6,5,5,shade);shape([[7,9],[19,9],[13,15]],shade)}
  else{r(11,4,4,7,shade);r(11,12,4,2,shade)}
  ctx.restore();
 }
 draw(); setInterval(draw,170);
})();
