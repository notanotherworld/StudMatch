// Only first-party assets. The matrix encodes the server-issued URL, never profile data.
window.inviteCards = (anchor, rows, current, campus) => {
  const box = document.createElement('details');
  box.id = 'inviteCards';
  box.innerHTML = `<summary style="cursor:pointer;padding:14px 0;font-weight:650">QR-код и карточки</summary>
    <select id="inviteFormat" aria-label="Формат приглашения" style="width:100%;height:46px;font:inherit;border-radius:12px">
      <option value="square">Пост · 1080 × 1080</option><option value="story">История · 1080 × 1920</option>
      <option value="wide">Баннер · 1200 × 630</option><option value="qr">Только QR-код</option>
    </select><img alt="Личный QR-код StudMatch" style="display:block;width:100%;margin-top:12px;border-radius:12px">
    <a id="saveInviteCard" style="display:block;text-align:center;padding:14px 0;color:inherit;text-decoration:underline">Скачать PNG</a>`;
  anchor.after(box);
  const select = box.querySelector('select');
  const save = box.querySelector('a');
  const preview = box.querySelector('img');
  const mascot = new Image();
  let started = false;
  function draw() {
    if (!current() || !box.open) return;
    const kind = select.value;
    const wide = kind === 'wide', story = kind === 'story';
    const canvas = document.createElement('canvas');
    const w = canvas.width = wide ? 1200 : 1080;
    const h = canvas.height = story ? 1920 : wide ? 630 : 1080;
    const ctx = canvas.getContext('2d');
    function qr(x,y,size) {
      const step = Math.floor(size/(rows.length+8));
      const inset = Math.floor((size-step*rows.length)/2);
      ctx.fillStyle = '#fff';
      ctx.fillRect(x,y,size,size);
      ctx.fillStyle = '#170e30';
      rows.forEach((row,i)=>[...row].forEach((v,j)=>{
        if (v==='1') ctx.fillRect(x+inset+j*step,y+inset+i*step,step,step);
      }));
    }
    function label(text,x,y,size,color='#fff') {
      ctx.fillStyle = color;
      ctx.font = `bold ${size}px Arial, sans-serif`;
      ctx.fillText(text,x,y,w-x-40);
    }
    if (kind==='qr') qr(0,0,w);
    else {
      const gradient = ctx.createLinearGradient(0,0,w,h);
      gradient.addColorStop(0,'#2c165e'); gradient.addColorStop(.52,'#6933cf'); gradient.addColorStop(1,'#c93283');
      ctx.fillStyle = gradient; ctx.fillRect(0,0,w,h);
      const top = story ? 205 : wide ? 0 : 30;
      const y = top + (wide ? 185 : 215);
      label('StudMatch',64,top+84,48,'#ffd3ed');
      label('Найди своих',64,y,wide ? 80 : 104);
      if (campus) {
        ctx.font = `bold ${wide ? 64 : 84}px sans-serif`;
        ctx.fillText(campus,64,y+100,wide ? 610 : 950);
      } else label('в университете',64,y+100,wide ? 78 : 102);
      label('Знакомства  /  Проекты  /  Карьера',66,y+176,wide ? 31 : 42,'#ffe8fa');
      if (wide) qr(710,95,440);
      else {
        const cy = story ? 1110 : 714;
        const radius = story ? 210 : 186;
        ctx.save();ctx.beginPath();ctx.arc(270,cy,radius,0,Math.PI*2);ctx.clip();
        if (mascot.naturalWidth) {
          const side = Math.min(mascot.naturalWidth,mascot.naturalHeight);
          ctx.drawImage(mascot,(mascot.naturalWidth-side)/2,(mascot.naturalHeight-side)/2,side,side,270-radius,cy-radius,2*radius,2*radius);
        } else label('SM',147,cy+48,148);
        ctx.restore();
        qr(530,cy-240,480);
      }
      label('Сканируй QR-код в Telegram',64,story ? 1530 : wide ? 527 : 1020,wide ? 36 : 47);
    }
    save.download = `StudMatch-${kind}.png`;
    preview.src = save.href = canvas.toDataURL('image/png');
  }
  select.onchange = draw;
  box.ontoggle = () => {
    if (!started && box.open) {
      started = true;
      mascot.onload = draw;
      mascot.src = '/static/webapp/assets/mascot_hero_3d.jpg';
    }
    draw();
  };
};
