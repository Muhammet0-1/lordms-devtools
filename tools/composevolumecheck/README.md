# ComposeVolumeCheck

**Compose yeniden dağıtımında uygulama başka bir volume adına mı yöneliyor?** ComposeVolumeCheck, iki yerel ve normalize edilmiş Docker Compose JSON dosyasında seçilen **tek servis ve tek mount hedefi** için açık çözülmüş volume adını karşılaştıran küçük bir Python aracıdır.

Dağıtım sonrasında beklediğiniz veriler görünmüyorsa olası nedenlerden biri farklı bir named volume kullanılmasıdır. Bu araç yapılandırmadaki ad değişimini görünür kılar. Farklı ad sonucu verinin silindiğini göstermez; aynı ad sonucu da veri sağlığını kanıtlamaz.

Python standart kütüphanesiyle çalışır; ek paket kurulumu gerekmez.

## Hızlı deneme

Depoyu indirdikten sonra `compose_volume_check.py` bulunan klasörde çalıştırın:

```console
python3 compose_volume_check.py demos/before.json demos/after-changed.json --service db --target /var/lib/postgresql/data --json
```

Sentetik örneğin çıktısı:

```json
{"durum":"farklı","çıkış_kodu":1,"ileti":"Seçilen bağlamanın açık volume adı girdiler arasında farklı. Bu sonuç fiziksel depolamayı, veri sağlamlığını veya güvenli güncellemeyi doğrulamaz."}
```

Bu örnek `1` çıkış koduyla biter. `demos/after-changed.json` yerine `demos/after-same.json` kullanıldığında aynı ad sonucu ve `0` üretilir. JSON seçeneğini kaldırırsanız Türkçe terminal mesajı alırsınız. Yardım için:

```console
python3 compose_volume_check.py --help
```

## Nasıl çalışır?

İki dosyada da `--service` ve `--target` ile aynı seçimi yapar. Seçilen mount içindeki `source` değerini üst düzey `volumes` kaydına bağlar ve **`volumes[source].name`** alanlarını karşılaştırır.

Açık `name` yoksa proje adından veya mantıksal source anahtarından ad üretmez. Mantıksal source değişip açık name aynı kalırsa sonuç `0` olur. Proje adı değişip açık volume adı sabit kalırsa da sonuç `0` olabilir.

| Çıkış kodu | Anlamı |
| --- | --- |
| `0` | Desteklenen kayıtlardaki açık çözülmüş adlar aynı. |
| `1` | Desteklenen kayıtlardaki açık çözülmüş adlar farklı. |
| `2` | Karar verilemedi, kapsam dışı durum veya girdi/çağrı hatası. |

Normal modda karşılaştırma stdout'a, hata stderr'e yazılır. `--json` modunda hatalar dahil sabit Türkçe alanlı JSON stdout'a yazılır. Adlar, yollar, ham JSON, servis/hedef argümanları ve ilgisiz girdi değerleri çıktıya yansıtılmaz.

## Gerçek girdileri hazırlama

Girdiler, amaçlanan **önce** ve **sonra** bağlamlarında kullanıcı tarafından ayrı ayrı normalize edilmelidir:

```console
docker compose config --format json > before.json
```

İlgili değişiklikten sonraki amaçlanan bağlamda:

```console
docker compose config --format json > after.json
```

Compose dosyaları, `-f` sırası, proje seçimi, profiller, çalışma dizini ve ortam değerleri her aşamada doğru seçilmelidir. İki komutu aynı bağlamda arka arkaya çalıştırmak bir önce/sonra değişikliği oluşturmaz. Normalizasyonu veya değişken çözümlemeyi kapatan seçenekler kullanmayın.

Bu hazırlık komutlarını araç çalıştırmaz. JSON'un gerçekten Compose tarafından üretildiğini veya doğru ortamı temsil ettiğini kanıtlayamaz. **Config JSON sır içerebilir; gerçek yapılandırmaları bu depoya eklemeyin.** Depodaki tüm örnek ve test girdileri sentetiktir.

## Sınırlar

**Aynı ad; aynı fiziksel depolama, veri sağlamlığı veya güvenli güncelleme kanıtı değildir.** Araç Docker host/context'ini, gerçek volume varlığını, veri içeriğini, veritabanı tutarlılığını, yedeği veya geri yüklemeyi incelemez. Kurtarma ve onarım yapmaz.

Seçilen bind veya anonymous mount, external volume, `local` dışı driver, boş olmayan `driver_opts`, volume subpath ve desteklenmeyen/çelişkili mount alanları kapsam dışıdır; `2` döndürür. Seçili servisin hedefleri kanonik mutlak POSIX yolları ve tekil olmalıdır. `/data/`, `/x/../data` ve `//data` gibi yollar sessizce `/data` kabul edilmez. Bilinmeyen mount tipi veya alanları da kararı engeller.

- Her girdi düzenli bir UTF-8 JSON dosyası ve en fazla **1 MiB (1.048.576 bayt)** olmalıdır.
- Kapsayıcı derinliği en fazla **64**: kök nesne/dizi `1`, her iç içe nesne/dizi bir seviye daha. Dizgelerdeki parantezler sayılmaz.
- Tamsayılar işaret hariç en fazla **128 basamak** olabilir. Sonlu olmayan sayılar reddedilir.
- Tüm JSON nesnelerinde yinelenen anahtarlar reddedilir; bozuk/eksik/çelişkili girdiden tahmin üretilmez.
- Source ve name için konservatif ASCII kümesi **`[A-Za-z0-9][A-Za-z0-9_.-]*`** kabul edilir. Bu küme dışındaki adlar, çözülmemiş interpolasyon ve kontrol karakterleri için karar verilmez.
- Dosyalar yalnız okunur. Okuma erişim zamanının (atime) değişmeyeceği iddia edilmez.

Araç **ağ, SSH, Docker socket, subprocess, telemetri, otomatik onarım, silme veya girdi yazımı yapmaz**. Docker güncellemesinin kendi başına veri sildiği veya bir müşterinin veri kaybına uğradığı iddia edilmez.

## Testler

Araç klasöründe:

```console
python3 -B -m unittest discover -s tests -v
```

Test düzeneği gerçek CLI çağrıları için subprocess kullanır; üretim aracı kullanmaz. Aynı/farklı ad, source veya proje değişirken aynı kalan ad, kapsam dışı mountlar, bozuk/büyük/derin/duplicate JSON, sır sentinel'leri ve girdi hash/mtime/izin koruması sınanır.

Yayın öncesinde **29 test ve 153 geliştirici CLI çağrısı** başarılıdır. Ayrı yerel QA'da **196/196 CLI çağrısı** da geçmiştir. Doğrulanan ortam **Python 3.14.8 / Linux x86_64**. **Windows ve macOS test edilmedi.** Gerçek Docker Engine, fiziksel depolama veya müşteri verisiyle entegrasyon testi yapılmadı. Yerel üretim raporları ve özel notlar bu depoya dahil değildir.

## Teknik kaynaklar

- [Docker Compose config](https://docs.docker.com/reference/cli/docker/compose/config/): Compose modelini birleştirme, değişken çözümleme ve JSON çıktısı.
- [Docker Compose volumes](https://docs.docker.com/reference/compose-file/volumes/): üst düzey volume kayıtları, açık `name`, external ve driver seçenekleri.

## Lisans

[MIT](LICENSE) — Copyright (c) 2026 Muhammet0-1.
