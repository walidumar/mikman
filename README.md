# Ruang Router

Memantau dan mengelola banyak MikroTik dari satu dashboard, dengan RouterOS v7 (REST API) maupun v6 (API biner).

## Memasang di Windows

Jalankan `dist/RuangRouter-Setup-1.2.1.exe` (Windows 10/11 64-bit) dan ikuti wizard-nya. Python sudah ada di dalamnya dan tidak perlu hak
administrator. Installer belum ditandatangani secara digital, jadi Windows bisa menampilkan peringatan SmartScreen.

- Aplikasi berjalan di latar belakang. Klik kanan ikonnya di dekat jam untuk membuka dashboard, mengatur jalan otomatis,
  atau keluar. Pemantauan hanya berjalan selama pengguna Windows itu masuk.
- Data ada di `%LOCALAPPDATA%\Ruang Router`, terpisah dari program, jadi tetap ada saat diperbarui. `aplikasi.log` di folder
  yang sama berisi pesan kesalahan.
- Memindahkan data dari versi folder: keluar dari kedua aplikasi, lalu salin isi `data` ke `%LOCALAPPDATA%\Ruang Router\data`.
- Opsi tambahan (lihat bagian Opsi) ditulis di `%LOCALAPPDATA%\Ruang Router\opsi.txt`, misalnya
  `--host 0.0.0.0 --cert C:\tls\cert.pem --key C:\tls\key.pem`.
- Memperbarui: jalankan installer versi baru. Mencopot: Settings, Apps, Ruang Router.

Membangun ulang installer setelah kode berubah: naikkan `VERSION` di `installer/build.py`, lalu `python installer/build.py`.

## Menjalankan tanpa dipasang

Hanya perlu Python 3.10 atau lebih baru. Tidak ada paket yang harus dipasang.

| Perintah | Kegunaan |
|---|---|
| `python app.py` (atau klik dua kali `jalankan.bat`) | Memakai router asli. Buat akun dashboard saat pertama dibuka. |
| `python app.py --demo` (atau `demo.bat`) | 10 router simulasi, dua di antaranya v6. Masuk dengan `demo` / `demo-router`. |

Buka <http://localhost:8600>. Data demo dan data asli disimpan terpisah.

## Mencari router

Tombol **Cari router** di halaman Ringkasan menampilkan MikroTik yang terlihat, lalu mengisi alamat, nama, dan protokolnya di
formulir. Username dan password tetap diisi sendiri.

- **Dari komputer ini**, dengan protokol yang sama dengan tab Neighbors di WinBox (MNDP, UDP 5678). Hanya menjangkau jaringan
  yang sama, dan Windows Firewall harus mengizinkan aplikasi ini menerima koneksi.
- **Dari tabel neighbor router yang sudah terdaftar**, untuk MikroTik di jaringan lain.

Untuk MikroTik baru yang ditemukan, aplikasi juga mencoba membuka port 443, 8729, 80, dan 8728 guna melihat layanan yang aktif.
Nama dan model di daftar berasal dari pengumuman yang tidak terverifikasi. Cocokkan MAC address dengan perangkatnya
sebelum mengisi password, terutama di jaringan yang dipakai banyak orang.

## Menyiapkan router

| RouterOS | Protokol di formulir | Service | Port |
|---|---|---|---|
| v7.1 ke atas | REST lewat HTTPS | `www-ssl` | 443 |
| v6 | API lewat TLS | `api-ssl` | 8729 |

Pilihan tanpa enkripsi (`www` 80, `api` 8728) tersedia, tetapi password router lewat di jaringan tanpa perlindungan.
Untuk v6, pakai rilis 6.49 terbaru bila bisa.

Klik **Tambah router**, isi alamatnya, lalu pilih skrip sesuai tingkat akses. Tempel hasilnya di Terminal WinBox.

| Tingkat akses | Policy (REST ditambah `rest-api`) | Cukup untuk |
|---|---|---|
| Hanya pantau | `read,api` | dashboard, topologi, melihat menu dan log |
| Pantau dan kelola | `read,write,test,api` | mengubah konfigurasi, ping, traceroute |
| Akses penuh | `read,write,policy,test,reboot,ftp,sensitive,password,sniff,api` | semua menu, termasuk user, password, file, backup, reboot, torch |

Tingkat akses router yang sudah terdaftar bisa diubah lewat tab **Pengaturan**. Skrip itu membuat:

- grup dengan policy di atas;
- user khusus yang hanya bisa masuk dari alamat komputer tempat aplikasi ini berjalan;
- sertifikat, lalu mengaktifkan service di tabel atas dengan sertifikat itu.

Bila firewall `input` di router ketat, izinkan port service itu dari alamat komputer ini. Klik **Tes koneksi**, lalu simpan.

## Dibandingkan dengan WinBox dan WebFig

| WinBox / WebFig | Di sini |
|---|---|
| Semua menu konfigurasi | Tab **Semua menu**. Di v7 daftar menu dan field dibaca dari router, jadi mengikuti versi dan paketnya. Di v6 memakai katalog bawaan; field yang tidak tercantum bisa diisi manual. |
| Tambah, ubah, salin, hapus, aktif/nonaktif, pindah urutan, perintah khusus | Tombol di atas tabel. Klik dua kali baris untuk mengubah. |
| Ping, Traceroute, Torch, Profile, IP Scan, WoL, Bandwidth Test | Tab **Alat**. Hasil muncul setelah durasi selesai, tidak mengalir langsung. Batas 60 detik. |
| Log, Files, Backup, Export | Tab **Log** dan **File** |
| New Terminal | Tab **Terminal**. Satu perintah lengkap setiap kali, tanpa Tab dan tanpa perintah interaktif. |
| Packet Sniffer | Menu `/tool sniffer`, hasilnya diunduh sebagai file |
| Undo / Redo | v7: perintah `undo` dan `redo` di halaman awal **Semua menu**. v6: ketik `/undo` di Terminal. |

Yang tetap memerlukan WinBox:

- **Safe Mode.** Tidak ada di API, jadi perubahan yang memutus koneksi tidak dibatalkan otomatis.
- **Masuk lewat MAC address atau RoMON**, misalnya ke router yang belum punya IP, dan **Netinstall**.
- **Grafik langsung per item** (queue, aturan firewall) dan **Design Skin**.
- **v6: mengunduh file di atas 4 KB**, termasuk backup. Keluaran terminal di atas 4 KB juga terpotong.

Mengunggah file berjalan dengan cara router mengambilnya dari komputer ini (`/tool fetch`) lewat port sementara tanpa
enkripsi. Windows Firewall harus mengizinkan Python.

## Mengubah atau menghapus router

Klik **Ubah** atau **Hapus** di daftar router pada halaman Ringkasan, atau buka routernya lalu tab **Pengaturan**. Menghapus
hanya mengeluarkan router dari aplikasi beserta riwayat trafiknya; konfigurasi di router tidak berubah.

## Cara angka dihitung

- **WAN** adalah interface yang dipakai default route aktif. Bisa diganti di Pengaturan router.
- **Total semua router** hanya menjumlahkan router yang WAN-nya langsung ke internet. Router di belakang router lain tidak
  ikut dijumlah karena trafiknya sudah lewat router induk. Bisa diubah per router.
- **Total hari ini dan 30 hari** dihitung sejak aplikasi berjalan. Trafik saat aplikasi mati tidak tercatat.
- **Host** adalah MAC unik dari tabel ARP (di luar sisi WAN) dan lease DHCP aktif.
- **Port switch dengan hardware offload**: trafik yang diteruskan langsung oleh chip switch bisa tidak terlihat penuh,
  tergantung model perangkat.

## Topologi

Digambar dari `/ip neighbor`, lalu tabel ARP, lalu subnet /29 sampai /31 yang sama. Bila link tidak muncul, aktifkan
neighbor discovery di port antar-router: `/ip neighbor discovery-settings`.

## Keamanan

- Password router dienkripsi di `data/nms.db` dengan kunci `data/secret.key`. Cadangkan keduanya, dan jangan bagikan
  folder `data`: siapa pun yang punya kedua file itu bisa membaca password router.
- Sertifikat router dikenali dari sidik jarinya. Bila berubah, aplikasi berhenti sebelum mengirim password.
- Setiap perubahan konfigurasi menampilkan perintah RouterOS yang setara dan peringatan bila bisa memutus koneksi
  aplikasi. Perubahan yang dikirim tercatat di halaman Catatan. Tidak ada pengembalian otomatis (Safe Mode tidak
  tersedia lewat API).
- Password dan kunci disamarkan di tabel dan di Catatan. Pengenalannya berdasarkan nama field, jadi password yang ditulis
  dengan cara lain di Terminal (misalnya lewat variabel skrip) bisa ikut tercatat.
- Terminal hanya memperingatkan perintah yang paling merusak, seperti reset dan reboot. Perintah lain langsung jalan.
- Secara bawaan dashboard hanya bisa dibuka dari komputer ini. Untuk LAN, pakai HTTPS:
  `python app.py --host 0.0.0.0 --cert cert.pem --key key.pem`

## Opsi

`--port 8600`, `--interval 5` (jeda pemantauan dalam detik), `--data FOLDER`.

## Isi folder

| File | Isi |
|---|---|
| `app.py` | server web, login, API dashboard |
| `nms/ros.py` | klien REST (v7) |
| `nms/rosapi.py` | klien API biner (v6) |
| `nms/poller.py` | pemantauan tiap router dan akumulasi |
| `nms/topology.py` | penyusunan topologi |
| `nms/discover.py` | pencarian router |
| `nms/config.py` | validasi, peringatan, dan pengiriman konfigurasi |
| `nms/explore.py` | semua menu, terminal, file |
| `nms/catalog.py` | daftar menu v6 |
| `nms/simulator.py`, `nms/simmenus.py` | router tiruan untuk demo dan uji |
| `web/` | tampilan |
| `installer/` | peluncur, installer, dan skrip pembangunnya |
| `tests/` | `python -m unittest discover tests` |
