// Dijalankan sebelum halaman digambar agar tema tidak berkedip.
try {
  const t = localStorage.getItem("tema");
  if (t) document.documentElement.dataset.theme = t;
} catch { /* penyimpanan diblokir: ikuti tema sistem */ }
