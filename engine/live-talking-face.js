/* iRUN live talking-face renderer. Browser-only, no external inference service.
   Audio-amplitude driven portrait animation; not phoneme-accurate SadTalker video. */
(function(global){
  'use strict';
  function create(img,canvas){
    const ctx=canvas.getContext('2d');
    let frame=0, source=null, analyser=null, audioCtx=null, data=null, speaking=false, mode='', amount=0, last=0, start=0, pulseUntil=0;
    let audio=null;
    const clamp=(v,a,b)=>Math.max(a,Math.min(b,v));
    function fit(){
      if(!img.naturalWidth)return;
      const w=img.naturalWidth,h=img.naturalHeight;
      if(canvas.width!==w||canvas.height!==h){canvas.width=w;canvas.height=h;}
      ctx.drawImage(img,0,0,w,h);
    }
    function draw(a){
      if(!img.complete||!img.naturalWidth)return;
      const w=canvas.width,h=canvas.height;
      ctx.drawImage(img,0,0,w,h);
      if(a<.015)return;
      // Mouth geometry calibrated to Truth Be Told's approved square portrait.
      const cx=w*.518,cy=h*.455,rx=w*.080,ry=h*.037,opening=h*.021*a;
      ctx.save();
      ctx.beginPath();ctx.ellipse(cx,cy+opening*.15,rx*.93,ry*.95,0,0,2*Math.PI);ctx.clip();
      // Warp image strips, keeping edges fixed and preserving the original lips.
      for(let j=-Math.ceil(rx);j<=Math.ceil(rx);j++){
        const x=cx+j, taper=Math.sqrt(Math.max(0,1-(j/rx)**2));
        const gap=opening*taper, y0=cy-ry, y1=cy+ry;
        const upper=ry-gap*.40,lower=ry-gap*.60;
        ctx.drawImage(img,x,y0,1,ry,x,y0,1,Math.max(.5,upper));
        ctx.fillStyle='#28110d';ctx.fillRect(x,cy-gap*.40,1,gap+.4);
        ctx.drawImage(img,x,cy,1,ry,x,cy+gap*.60,1,Math.max(.5,lower));
      }
      ctx.restore();
    }
    function stop(){
      speaking=false;mode='';cancelAnimationFrame(frame);frame=0;amount=0;
      if(source){try{source.disconnect();}catch(e){}source=null;}
      if(analyser){try{analyser.disconnect();}catch(e){}analyser=null;}
      if(audio){audio=null;}
      fit();canvas.classList.remove('active');
    }
    function tick(t){
      if(!speaking)return;
      let target=0;
      if(mode==='audio'&&analyser&&audio&&!audio.paused&&!audio.ended){
        analyser.getByteTimeDomainData(data);
        let sum=0;for(const x of data){const v=(x-128)/128;sum+=v*v;}
        const rms=Math.sqrt(sum/data.length);
        target=clamp((rms-.013)*7,0,1);
      }else if(mode==='speech'){
        const p=t-start;
        target=(t<pulseUntil||pulseUntil===0)?(.12+.68*Math.pow(Math.max(0,Math.sin(p*.017)),1.4))*(.6+.4*Math.abs(Math.sin(p*.007))):0;
      }
      const dt=Math.min(50,Math.max(1,t-(last||t-16)));last=t;
      amount+=(target-amount)*(1-Math.exp(-dt/(target>amount?35:65)));
      draw(amount);
      frame=requestAnimationFrame(tick);
    }
    function begin(kind){
      cancelAnimationFrame(frame);speaking=true;mode=kind;start=performance.now();last=0;pulseUntil=0;amount=0;
      fit();canvas.classList.add('active');frame=requestAnimationFrame(tick);
    }
    // Unlock from the click / microphone gesture, important on Safari.
    function unlock(){
      try{const AC=global.AudioContext||global.webkitAudioContext;if(!AC)return Promise.resolve(false);
        if(!audioCtx)audioCtx=new AC();
        return audioCtx.resume().then(()=>audioCtx.state==='running').catch(()=>false);
      }catch(e){return Promise.resolve(false);}
    }
    async function attach(element){
      stop();audio=element;
      if(!await unlock()){begin('speech');return;}
      try{
        source=audioCtx.createMediaElementSource(element);analyser=audioCtx.createAnalyser();analyser.fftSize=512;
        data=new Uint8Array(analyser.fftSize);source.connect(analyser);analyser.connect(audioCtx.destination);
        begin('audio');
      }catch(e){begin('speech');}
    }
    function speech(){stop();begin('speech');}
    function boundary(){if(mode==='speech')pulseUntil=performance.now()+330;}
    img.addEventListener('load',fit);fit();
    return {unlock,attach,speech,boundary,stop};
  }
  global.IRUNLiveTalkingFace={create};
})(window);
