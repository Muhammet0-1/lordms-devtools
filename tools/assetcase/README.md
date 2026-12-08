# AssetCase

**Desteklenen yerel varlık yollarını kontrol eden küçük, çevrimdışı Python CLI.**
[English](README.en.md) · Sürüm 1.0.0 · Yayın öncesi inceleme paketi

`Logo.png` diskte dururken HTML `logo.png` istiyor olabilir. AssetCase küçük statik çıktı klasörlerinde `img src`, `script src` ve `rel` değeri `stylesheet` içeren `link href` yollarını gerçek dizin girdileriyle karşılaştırır. Eksik dosya, harf farkı ve birden fazla aday ayrı raporlanır. Otomatik düzeltme/rename yapmaz. Güvenlik tarayıcısı veya bütün site için sağlamlık garantisi değildir.

## Çalıştırma

Linux/POSIX, Python 3.14, ek bağımlılık yok. Bu sürüm Linux x86_64 / Python 3.14.9 ile sınandı; Windows/macOS ve diğer Python sürümleri denenmedi. Güvenli fd/no-follow API'leri olmayan platformlarda `platform_unsupported`, çıkış 2 verir. Windows desteği iddia edilmez.

```console
python3 -B assetcase.py ./dist
python3 -B assetcase.py ./dist --format json
python3 -B assetcase.py examples/demo
python3 -B assetcase.py examples/fixed --format json
python3 -B -m unittest discover -s tests -v
```

Çıktı yalnız stdout'a yazılır. Dosya yazımı, ağ, shell veya hesap işlemi yoktur. Program varlık gövdelerini açmaz; ad/stat bilgisi kullanır. Kök içinde normal `.html`/`.htm` dosyaları (uzantının harfleri dahil) strict UTF-8/UTF-8 BOM ile okunur. HTML dışındaki encoding'ler desteklenmez. HTML olarak keşfedilmiş bir dosya başka bir HTML tarafından asset diye referans edilse bile HTML taramasında okunur. `.html` adı taşıyan dosyalar HTML kapsamındadır.

## Yolların anlamı

- Göreli yol, referansı taşıyan HTML dosyasının klasörüne göredir. `/assets/a.png` komutta seçilen statik kökten başlar; işletim sistemi kökünden başlamaz. Dosya girdisini değil, site çıktısının kökünü verin. Alt dizinde barındırılan sitelerde build base-path ayarını ayrıca gözden geçirin.
- Query ve fragment eşleştirmeye katılmaz, rapora yazılmaz. `a.png?v=1#x` → `a.png`. Yüzde çözümü yalnız bir kez ve strict UTF-8 ile yapılır. `a%20b.png` boşluk içeren dosyaya gider; `+` aynen kalır.
- `.`/`..` varlık yollarında kök içinde sadeleştirilir; son `/`, `/.` veya `/..` dizin anlamını korur ve normal dosyayla exact eşleştirilmez. Komutta verilen kökün her bileşeni sadeleştirilmeden açılıp doğrulanır; geçersiz dosya/dizin veya symlink bileşeni sonradan `..` ile gizlenemez; kökün dışına çıkış reddedilir. Bozuk yüzde, kodlanmış `/`, `\\`, `?`, `#`, kontrol/bidi karakterleri, ters slash, baş/son boşluk ve sürücü/iki nokta içeren yollar görünür desteklenmeyen girdidir. Bunlar tahmin edilmez.
- Her bileşende tam ad varsa o kazanır. Tam ad yoksa Unicode `casefold()` yalnız **aday** üretir. Tek aday `case_mismatch`; birden fazla aday `ambiguous` olur. Araç adları eşit saymaz veya düzeltmez. Harf farkı olan üst klasörler de raporlanır. Aday listesi en çok 8 ad gösterir; `candidate_count` toplamdır. Liste üst klasörde belirsizse arama orada durur.
- NFC normalleştirmesiyle bulunan farklı yazımlar `unicode_candidate` ve çıkış 2'dir. Unicode normalleştirmesi sessiz uygulanmaz. Exact yazım mevcutsa başka benzer ad bulunması exact sonucu bozmaz.

## Sonuç ve çıkış kodu

| Kod | `status` | Anlam |
| --- | --- | --- |
| 0 | `supported_checks_no_findings` | Yalnız desteklenen yerel yol kontrollerinde bulgu yok. Sıfır yerel kontrol ve yalnız uzak referanslar da 0 verebilir; `checked`/`excluded` sayılarına bakın. |
| 1 | `path_findings` | `missing`, `case_mismatch`, `ambiguous` veya normal dosya yerine klasör (`not_file`) bulundu. |
| 2 | `incomplete` | Geçersiz girdi, okunamayan/desteklenmeyen alan, platform veya sınır nedeniyle kapsam eksik. Bulgu da olsa **2, 1'e önceliklidir**; bulgular korunur. |

`counts.references_total = counts.checked + counts.excluded`. `checked`, exact dahil desteklenen dosya yolu karşılaştırması sayısıdır; 1 koduna neden olan sonuçlar bu sayıya dahildir. HTML/dizin sorunları `issues` içindedir; referans sayısına katılmaz. `exclusions` neden bazında sayar. JSON `schema_version: 1`, sabit anahtar sırası ve sıralı dizin/HTML dolaşımı kullanır. Saat, girdi kökünün mutlak yolu ve işletim sistemi hata ayrıntısı eklenmez. Kararlı snapshot üzerinde tekrarlanan komut aynı bayt çıktısını verir. Argüman sözdizimi hataları argparse stderr + 2'dir; tarama sonucundaki JSON sözleşmesine dahil değildir. CTRL-C normal Python iptal davranışıdır.

Rapor yolları `$ROOT/` önekiyle gösterilir. Terminal ve JSON ASCII kaçışları kullanır; raw HTML ve query/fragment değerleri yoktur. Dosya adları yine özel bilgi içerebilir; raporu paylaşmadan inceleyin.

## Görünür kapsam ve sınırlar

Uzak/protokolsüz `//`/`data:`/diğer şemalar ve yalnız fragment referansları **denetlenmedi** olarak sayılır; tek başına 2 yapmaz. Query-only ve boş/eksik `img src` desteklenmez. Inline script için src aranmaz. Stylesheet olmayan linkler ve normal sayfa linkleri kapsam dışıdır, referans sayısına eklenmez.

Herhangi bir `<base>` bulunan belgede bütün yerel referanslar atlanır ve 2 verilir (target-only dahil ihtiyatlı politika). `img`/`source srcset`, görünen inline CSS `url()`/`@import`, template/SVG/MathML bağlamı, yinelenen öznitelik, yarım kalmış markup veya geçersiz sayısal karakter referansı görünür eksik kapsamdır. HTMLParser tam HTML validator değildir: her bozuk HTML biçimi yakalanmaz. Tarayıcıyla aynı DOM oluşturulduğu iddia edilmez.

**Her rapordaki limitations alanı da okunmalıdır.** CSS dosyalarının içindeki `url()`/`@import`, dinamik JS, framework routing ve sunucu rewrite'ları değerlendirilmez. CSS dosyasının varlığı, içindeki görsellerin kontrol edildiğini göstermez. MIME türü, görsel decode, HTTP/CORS/CSP, ekran yerleşimi ve güvenlik ayrı işlerdir. Çıkış 0 bu kapsam dışı alanları tamamlanmış saymaz.

Symlink hiçbir seviyede izlenmez (kökün üst bileşenleri dahil). Ağaçtaki symlink/special dosya atlanır ve 2 üretir. Dizinler fd ile açılır, son HTML için no-follow + normal dosya kontrolü yapılır; içerik okunmadan önce/sonra stat karşılaştırılır. Varlık için yalnız metadata okunur. Sabit, güvenilir yerel snapshot kullanın; eşzamanlı düşmanca rename/mount değişikliklerine karşı bir sandbox değildir.

Sabit varsayılan limitler: 1.000 HTML, her HTML 2 MiB, toplam HTML okuması 32 MiB, 20.000 referans/ayrıştırıcı olay bütçesi, 50.000 dizin girdisi, 64 klasör derinliği, 1.024 karakter göreli yol, ad başına 255 UTF-8 bayt, en çok 20.000 ayrıntılı sorun ve bir limit bildirimi. Dizin girdileri sıralamadan önce sınırlanır. Limitler otomatik yükseltilmez. Limit ve eksik okuma çıkış 2'dir; bu kısmi çıktıyı temiz sonuç saymayın. İleride özel API limitleri kullanılsa da CLI bu sürümde sabittir.

## Sentetik örnek ve tekrar kontrolü

`examples/demo` dört yerel referans içerir. `assets/logo.png` için gerçek aday `assets/Logo.png`, `assets/hero.png` için dosya eksik; CSS ve script exact. Sonuç: checked=4, excluded=0, çıkış 1. `examples/demo.expected.json` gerçek CLI çıktısıdır. `examples/fixed` ayrı düzeltilmiş fixture'dır; dört exact ve çıkış 0 beklenir. Bunlar müşteri verisi veya gerçek site kontrolü değildir. Araç demoyu değiştirmez.

Önce HTML'in istediği yol ile dağıtılan dosyayı karşılaştırın. Harf yazımını veya build kopyalama adımını kendiniz düzeltip statik çıktıyı yeniden üretin. Sonra aynı komutu ve tarayıcı testini tekrar çalıştırın. Linux sonucu diğer işletim sistemlerinin kanıtı değildir.

## Alternatifler ve lisans

[htmltest](https://github.com/wjdp/htmltest) üretilmiş HTML için daha geniş kontroller sunar. [Lychee](https://lychee.cli.rs/recipes/local-folder/) yerel kök ve gerektiğinde URL remapping ile kullanılabilir. Bu araçlar bu görevde kurulmadı/çalıştırılmadı; AssetCase için ilk/benzersiz ya da daha iyi iddiası yoktur.

Önerilen lisans: [MIT](LICENSE), 2026 Muhammet Sarıdoğan. Bu çalışma için yazılmış kaynak/test ve sentetik fixture'lar dağıtımdadır; üçüncü taraf kod, font, müşteri verisi veya bağımlılık paketlenmez. Hak sahipliği ve son lisans/yayın seçimi kullanıcı onayındadır. [MIT resmî metni](https://opensource.org/license/mit).
