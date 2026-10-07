# Kurulum ve yayın hazırlığı

## Yerel kurulum

Aktif sanal ortamda:

```bash
python -m pip install -r requirements.txt
python -m pip check
```

Mevcut `.env` dosyasını örnek dosyayla değiştirmeyin. `.env.example` gizli bilgi içermeyen bir şablondur; boş `DATABASE_URL` ile uygulama başlatılmaz.

## Yerel kullanım

Bilgisayarda:

```bash
python -m uvicorn main:app --reload --no-proxy-headers
```

Aynı yerel ağdaki telefondan:

```bash
python -m uvicorn main:app --reload --host 0.0.0.0 --no-proxy-headers
```

Telefon için bilgisayarın LAN adresi kullanılır. Bu komutlar internet yayını için değildir. `0.0.0.0` tüm yerel ağ arayüzlerini dinler; yalnızca güvenilir ağda kullanılmalı, modem port yönlendirmesi açılmamalı. LAN IP üzerinden web tarayıcısı kullanılacaksa o frontend origin'i geliştirme CORS listesine açıkça eklenmelidir; native uygulama tarayıcı CORS kuralına tabi değildir.

## Yayın kuralları

- `APP_ENV=production` açıkça ayarlanmalı.
- `CORS_ORIGINS` yalnızca gerçek HTTPS frontend adreslerini içermeli; sonunda `/` olmamalı.
- `ALLOWED_HOSTS` gerçek backend alan adını içermeli.
- Mevcut arka plan görevleri nedeniyle tek worker/tek instance kullanılmalı. İkinci instance aynı takip taramalarını başlatabilir; ölçekleme hazır sayılmaz.
- Yayında `--reload` kullanılmamalı.
- HTTPS ve güvenilir proxy adresleri hosting seçilince yapılandırılmalı. Yalnızca proxy adresleri güvenilir kabul edilmeli; backend'e proxy dışından erişim engellenmeli.
- Proxy için gelişigüzel `*` güveni verilmemeli. Proxy başlıkları kapalıyken proxy arkasındaki IP limitleri gerçek kullanıcıları değil proxy IP'sini görür; bu yüzden yerel başlatma komutu nihai yayın komutu değildir.
- Veritabanı ve Firebase sırları frontend'e veya Git'e konulmamalı. `.gitignore` önceden eklenmiş sırları Git geçmişinden temizlemez.
- Veritabanı bağlantısının TLS/sertifika doğrulaması hedef sağlayıcıya göre ayrıca yapılandırılmalı; kontrol edilmeden hazır sayılmaz.
- Migration öncesinde yedek alınmalı; migration ayrı onayla uygulanmalı.
- Bu belge otomatik deployment veya migration başlatmaz.
- CORS ve Host kontrolü kimlik doğrulamanın yerine geçmez. Admin listesi boş olduğunda yönetim endpoint'leri kapalı kalır.

Firebase'in mevcut kodu Application Default Credentials kullanır. Servis hesabı dosyası gerekirse proje dışında, erişimi sınırlı bir konumda tutulmalı; sunucu ortamındaki `GOOGLE_APPLICATION_CREDENTIALS` o dosyayı göstermelidir. [Resmi Firebase kurulum belgesi](https://firebase.google.com/docs/admin/setup)

## Doğrulama sınırı

Temiz kurulum Windows/Python 3.12'de doğrulandı. Hedef sunucu, PostgreSQL TLS ve gerçek cihaz push testi ayrıca gerekli. Doğrudan bağımlılık sürümleri sabittir; tam transitif/hash kilidi ve bağımlılık güvenlik taraması henüz tamamlanmadı.

Yerel yedek/ayrı test veritabanına restore kontrolü tamamlandı. Yedek şifreli değildir; otomatik yedekleme ve farklı fiziksel konumda kopya ayrıca kurulmalıdır.
