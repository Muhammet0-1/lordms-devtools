# LordMS DevTools

[![CI](https://github.com/Muhammet0-1/lordms-devtools/actions/workflows/ci.yml/badge.svg)](https://github.com/Muhammet0-1/lordms-devtools/actions/workflows/ci.yml)
[![Lisans: MIT](https://img.shields.io/badge/lisans-MIT-green.svg)](#lisans)

[English](README.en.md)

Yayın, dağıtım ve yedek öncesi kontroller için küçük, çevrimdışı ve salt okunur araçlar. Her araç tek bir soruya cevap verir, ağa çıkmaz, dosyaları değiştirmez ve yalnız Python standart kütüphanesi ya da düz JavaScript kullanır.

Bu araçlar önceden ayrı depolardaydı. Commit geçmişleri korunarak burada toplandı; eski depolar arşivlendi ve buraya yönlendiriyor.

## Araçlar

| Araç | Sorduğu soru | Dil |
| --- | --- | --- |
| [AssetCase](tools/assetcase) | Statik HTML çıktısındaki yerel dosya yolları diskte var mı, harf farkı var mı? | Python |
| [BackupCompare](tools/backupcompare) | Yedek klasöründeki dosyalar kaynakla gerçekten aynı mı (SHA-256)? | Python |
| [ComposeVolumeCheck](tools/composevolumecheck) | Compose yeniden dağıtımında servis başka bir volume adına mı yöneliyor? | Python |
| [CookieDelta](tools/cookiedelta) | İki maskelenmiş `Set-Cookie` başlığının öznitelikleri nasıl değişti? | JavaScript (tarayıcı) |
| [EnvContract](tools/envcontract) | İki dotenv dosyasında eksik/fazla anahtar var mı? Değerler yazdırılmaz. | Python |
| [JSON Response Diff](tools/json-response-diff) | İki JSON yanıtı arasında hangi alanlar değişti? | Python |
| [RedirectMapCheck](tools/redirectmapcheck) | CSV yönlendirme planında çakışma, tekrar, döngü veya zincir var mı? | Python |
| [ZipScope](tools/zipscope) | Son ZIP'in içeriği onaylanmış dosya listesiyle eşleşiyor mu? | Python |

## Kullanım

Her aracın kendi README'si kurulum, örnek ve sınırları anlatır. Genel kalıp:

```sh
git clone https://github.com/Muhammet0-1/lordms-devtools
cd lordms-devtools/tools/envcontract
python3 envcontract.py examples/reference.env examples/target.env
```

Python araçları 3.10+ sözdizimi kullanır; doğrulanan ortam Linux x86_64 ve CPython 3.14'tür. Windows ve macOS test edilmedi.

## Testler

Her push'ta GitHub Actions bütün araçların testlerini ayrı ayrı çalıştırır ([ci.yml](.github/workflows/ci.yml)). Yerelde:

```sh
cd tools/<araç> && python3 -B -m unittest discover -s tests -v
cd tools/backupcompare && python3 -B ci/run_tests.py --suite development
cd tools/cookiedelta && node tests/core.test.cjs
```

## Sınırlar

Bu araçlar inceleme sinyali üretir; güvenlik taraması, onarım veya garanti değildir. "Aynı" sonucu veri sağlığını, "farklı" sonucu veri kaybını kanıtlamaz. Sınırlar her aracın README'sinde ayrıca yazılıdır.

## Lisans

Her araç kendi klasöründeki `LICENSE` dosyasıyla MIT lisanslıdır.

Araçlar Muhammet Sarıdoğan (LordMS) tarafından kapsamlandırılıp doğrulandı; geliştirmede yapay zekâ desteği kullanıldı. Yazılar ve rehberler: [lordms.net](https://lordms.net)
