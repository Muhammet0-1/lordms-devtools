# JSON Response Diff

[English documentation](README_EN.md)

İki **yerel UTF-8 JSON dosyasını** soldan sağa karşılaştıran çevrimdışı Python CLI. Çalıştırmak ve test etmek için yalnız Python standart kütüphanesi gerekir. Araç için paket kurulumu, API, ağ, telemetri veya hesap gerekmez; mevcut Python kullanılır. Girdileri yalnız okumak için açar; çıktı varsayılan olarak terminaldedir.

## Hızlı başlangıç

Paket dizininde:

```bash
python3 json_response_diff.py examples/before.json examples/after.json
python3 json_response_diff.py examples/before.json examples/after.json --format json
python3 json_response_diff.py examples/before.json examples/after.json --exclude /request_id
python3 json_response_diff.py --help
python3 -m unittest discover -s tests -v
```

İlk iki örnek 10 fark ve çıkış `1` üretir. `/request_id` hariç tutulunca 9 fark kalır. Eşleşmeyi görmek için aynı dosyayı iki kez verin:

```bash
python3 json_response_diff.py examples/before.json examples/before.json
```

Gözlenen ortam: CachyOS, Python **3.14.8**. Başka Python sürümlerinde veya işletim sistemlerinde test edilmedi. Kaynak Python 3.10+ sözdizimi kullanır; bu bir sürümler arası başarı iddiası değildir.

## Karşılaştırma kuralları

- `left` temel, `right` yeni belgedir. `added`: sağda var/solda yok. `removed`: solda var/sağda yok. `changed`: iki tarafta var ve tür/değer farklı.
- Nesne anahtar sırası fark sayılmaz. Anahtarlar Unicode kod noktası sırasıyla, dizi indisleri artan sayısal sırayla raporlanır. Diziler sıra duyarlıdır; eleman kaydırma/eşleme algoritması yoktur.
- Eksik alan ile `null`, `false` ile `0`, `true` ile `1` farklıdır. Tam sayı tokeni `1`, ondalık/üs içeren token `1.0` veya `1e0` ile farklıdır.
- Aynı sayı kategorisindeki değerler hassasiyet kaybı olmadan `Decimal` ile karşılaştırılır. `1.0`, `1.00`, `1e0` eşittir. `-0` = `0`; `-0.0` = `0.0`. Yaklaşık karşılaştırma veya tolerans yoktur.
- Metinler birebir karşılaştırılır; Unicode normalizasyonu yapılmaz. Geçerli surrogate çiftleri kabul edilir, tek başına surrogate reddedilir.
- Bir nesne/dizi tamamen eklenmiş, silinmiş veya tür değiştirmişse kendi yolunda **tek fark** oluşturur. Rapor bu bileşik değerin türü ve eleman/anahtar sayısını gösterir; alt ağacı tekrar listelemez. Yama, dosyayı yeniden oluşturma ya da tüm ham değerlerin dökümü değildir.

## JSON Pointer ve açık dışlama

Kök yol boş metindir: `""`. `/` boş adlı anahtarı, `/items/0` ilk dizi elemanını gösterir. Bir anahtardaki `~` → `~0`, `/` → `~1`: `meta["a/b"]["~key"]` yolu `/meta/a~1b/~0key` olur. URI fragment biçimi (`#/id`) ve yüzde kodlaması çözülmez.

```bash
python3 json_response_diff.py examples/before.json examples/after.json \
  --exclude /request_id --exclude /meta/a~1b/~0key
```

Varsayılan dışlama **yoktur**. `owner`, `tenant`, `id`, `request_id` dahil her alan karşılaştırılır. `/id`, `/nested/id` veya `/id2` alanını dışlamaz. `/*` joker değildir; yalnız adı `*` olan kök anahtarı eşler. Var olmayan dışlama yolu etkisizdir. Dizi yolu tam indis kullanır: `/items/01`, `/items/1` ile aynı değildir.

Seçilen yolun **değeri** dışlanır; o değer bir nesne/dizi ise tüm içeriği dışlanır. `/a/x` seçilmesi, `/a` nesnesinin tamamen silinmesini gizlemez: fark `/a` yolundadır. Açık `--exclude ''` tüm kök değeri dışlar. Bu seçenek eşleşme üretebilir; rapordaki `excluded` alanı her zaman seçimleri gösterir. Dışlama bir maskeleme veya redaksiyon özelliği değildir. Her iki girdi, dışlamadan önce doğrulanır; geçersiz veri dışlama ile kabul edilmez.

## Çıktı ve çıkış kodları

| Kod | Anlam |
| --- | --- |
| `0` | Geçerli belgeler seçilen dışlamalarla eşleşiyor |
| `1` | Geçerli belgeler arasında fark var |
| `2` | Kullanım/girdi/çıktı hatası veya tamamlanamayan karşılaştırma |

Metin sonucu stdout'a, metin hataları stderr'e yazılır. `--format json` ile sonuçlar ve hatalar stdout'ta tek JSON belgesidir; hata halinde `status: "error"`, `complete: false` ve `error` bulunur, kısmi `differences` verilmez. `--help` ve `--version` normal metin üretir ve `0` döner. Bilinmeyen seçenekler hata verir; `--output` özelliği yoktur. Çıktı teslim edilemezse `2` döner; kapanmış boru alıcıya hata raporu ulaştıramayabilir.

Makine çıktısı `schema_version: 1`, `direction: "left_to_right"`, `status`, `complete`, sıralı `excluded`, `summary` ve `differences` içerir. Bir skaler fark kaydı gerçek örnekten:

```json
{
  "kind": "changed",
  "path": "/count",
  "before": {"type": "integer", "value": "1"},
  "after": {"type": "decimal", "value": "1.0"}
}
```

Sayıların `value` alanı **metindir**; başka JSON okuyucularında hassasiyet kaybını önler. Boolean, null ve metin değerleri doğal JSON türündedir. Nesne/dizi özetleri `{"type":"object","size":3}` biçimindedir. Eksik tarafın `before`/`after` alanı yoktur; eksik değer `null` ile temsil edilmez. Raporlar ASCII kaçışları kullanır; terminal kontrol karakterleri çalıştırılmaz.

## Sabit kaynak sınırları

| Sınır | Değer |
| --- | --- |
| Her dosya | En fazla 4 MiB = 4.194.304 bayt |
| Nesne/dizi derinliği | En fazla 64 kapsayıcı; skaler kök derinliği 0 |
| Her dosyada sözcüksel token | En fazla 100.000; anahtar/metin/sayı/sabit ve her açılan kapsayıcı sayılır |
| Raporlanan fark | En fazla 10.000 |
| Rapor | En fazla 8 MiB UTF-8; JSON biçimindeki kaçışlar dahil |
| Sayı tokeni | En fazla 128 karakter; üs mutlak değeri en fazla 10.000 |
| `--exclude` | En fazla 100 seçenek, her yol en fazla 1.024 UTF-8 bayt |

Sınırları yükselten bir seçenek yoktur. Derinlik ve token taraması JSON ağacı oluşturulmadan önce yapılır. Boyut sınırı hem dosya bilgisi hem sınırlı okuma ile uygulanır. Yinelenen anahtarlar (kaçışla aynı anahtar dahil), `NaN`/`Infinity`/`-Infinity`, bozuk UTF-8/JSON, UTF-8 BOM, tek surrogate, okunamayan girdi ve normal dosya olmayan FIFO/dizin/aygıt reddedilir. Normal dosyaya giden sembolik bağ kabul edilir.

Bu sınırlar işletim sistemi düzeyinde evrensel bir bellek/süre garantisi değildir. CLI kendisi CPU/RAM kotası kurmaz. `tests/resource_probe.py`, Linux'ta her alt süreci 256 MiB adres alanı, 5 saniye CPU ve 10 saniye duvar süresiyle sınırlandırarak sentetik senaryoları denetler.

## Testler

```bash
python3 -m unittest discover -s tests -v
# İsteğe bağlı Linux kaynak denetimi:
python3 tests/resource_probe.py
```

2026-10-19 tarihinde CachyOS ve Python 3.14.8 üzerinde 35 otomatik test geçti; başarısız ve atlanan test yoktu. Sekiz sentetik kaynak probu da geçti. Girdi hashleri testlerde ve kaynak problarında değişmedi. Başka işletim sistemleri veya Python sürümleri için başarı iddiası yoktur. CI iş akışı bu depoya eklenmemiştir; yukarıdaki komutlar elle çalıştırılabilir.

## Lisans

[MIT](LICENSE) — Copyright (c) 2026 Muhammet0-1.
