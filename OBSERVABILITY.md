# لاگ و پایش PaymentAgent

همهٔ ۱۳ سرویس برنامه، شامل Worker، فقط از دو sink استفاده می‌کنند: `Console` روی stdout و wrapper مربوط به `Async`. هیچ File sink یا اتصال مستقیم Serilog به Elasticsearch وجود ندارد. قالب رسمی `Elastic.CommonSchema.Serilog` هر رویداد را در یک خط JSON سازگار با ECS تولید می‌کند؛ newlineهای stack trace داخل رشتهٔ JSON escape می‌شوند.

## مسیر لاگ

```mermaid
flowchart LR
    Services["13 .NET services"] --> Async["Serilog Async → Console"]
    Async --> Docker["Docker json-file + rotation"]
    Docker --> Filebeat["Filebeat filestream → container → ndjson"]
    Filebeat --> ES["Elasticsearch: paymentagent-logs"]
    ES --> Kibana["Kibana Discover"]
```

Elasticsearch، Kibana و Filebeat همگی نسخهٔ یکسان و مشخص `9.2.2` دارند. سرویس یک‌باراجرای `observability-setup` پس از آماده‌شدن Elasticsearch، policy، index template و write alias را ایجاد می‌کند و با کد صفر خارج می‌شود؛ این سرویس، اپلیکیشن دائمی جدید نیست. Filebeat پس از موفقیت همین setup شروع می‌شود.

سرویس‌های برنامه به Elastic وابستگی startup ندارند. خرابی Elastic مسیر بانکی و liveness را متوقف نمی‌کند؛ Filebeat مسئول retry ارسال است. Compose مستقل هر سرویس، فقط همان سرویس را اجرا می‌کند و stdout آن نیز JSON است. جمع‌آوری مرکزی هنگام اجرای Compose ریشه در دسترس است.

## اجرا و مشاهده

از ریشهٔ پروژه:

```powershell
docker compose config --quiet
docker compose up --build -d --wait --wait-timeout 600
docker compose exec -T kibana /usr/share/kibana/node/glibc-217/bin/node /usr/share/kibana/setup.mjs
```

سپس `http://127.0.0.1:5601/app/discover` را باز کنید. اسکریپت setup، data view با نام **PaymentAgent logs**، الگوی `paymentagent-logs-*` و فیلد زمان `@timestamp` می‌سازد و آن را پیش‌فرض می‌کند؛ اجرای دوبارهٔ آن مجاز است.

فیلترهای نمونه در Discover:

```text
service.name : "BankIntegration"
event.action : "http.request.completed"
http.response.status_code >= 500
error.type : *
trace.id : "<trace-id>"
labels.CorrelationId : "<correlation-id>"
```

برای مشاهدهٔ مستقیم stdout یک سرویس:

```powershell
docker compose logs --tail 10 --no-log-prefix bank-integration
docker compose exec -T filebeat filebeat -e test config --strict.perms=false --path.data /tmp/filebeat-config-check
docker compose exec -T filebeat filebeat -e test output --strict.perms=false --path.data /tmp/filebeat-output-check
```

Elasticsearch روی میزبان منتشر نمی‌شود؛ دسترسی تشخیصی از شبکهٔ Compose است:

```powershell
docker compose exec -T elasticsearch curl --fail --silent http://127.0.0.1:9200/_cluster/health
docker compose exec -T elasticsearch curl --fail --silent http://127.0.0.1:9200/paymentagent-logs-*/_count
```

## قرارداد یک رویداد برای هر درخواست

`ExceptionLoggingMiddleware` اولین middleware صریح برنامه است و ثبت پایان درخواست و مدیریت خطا را یکجا انجام می‌دهد. این middleware در `finally` دقیقاً یک رویداد با `event.action=http.request.completed` برای هر درخواست ورودیِ رسیده به pipeline ثبت می‌کند؛ `/healthz` و پاسخ‌های 404 نیز استثنا نیستند.

- پاسخ موفق و پاسخ خطای بدون exception: فیلد `error` اصلاً در JSON وجود ندارد.
- exception کنترل‌شدهٔ وابستگی: همان یک رویداد با exception اصلی و inner exception در stack trace ثبت و پاسخ عمومی 503 داده می‌شود.
- exception پیش‌بینی‌نشده: همان یک رویداد دارای exception با پاسخ عمومی 500 ثبت می‌شود؛ جزئیات exception فقط در لاگ هستند.
- اگر header پاسخ قبلاً ارسال شده باشد، پاسخ قابل بازنویسی نیست؛ اتصال abort می‌شود و همان یک رویداد با `ResponseAborted=true`، exception و status واقعاً ارسال‌شده ثبت می‌شود.
- لغو درخواست توسط client به‌صورت cancellation ثبت می‌شود؛ اگر پاسخ شروع نشده باشد status تشخیصی 499 استفاده می‌شود.

موفقیت با Information، خطای 4xx و cancellation با Warning و خطای سرور با Error ثبت می‌شود. لاگ‌های شروع و توقف Worker، startup و رخدادهای مستقل از درخواست همچنان وجود دارند؛ تضمین یک رویداد مربوط به پایان هر درخواست در هر سرویس است.

از `UseSerilogRequestLogging` و logger جداگانه در catchهای endpoint استفاده نشده است. logging پیش‌فرض HttpClient با `RemoveAllLoggers` غیرفعال است. `CorrelationHandler` بدون ایجاد رویداد اضافه، خلاصهٔ فراخوانی‌های خروجی را در `metadata.Dependencies` همان رویداد ورودی قرار می‌دهد: نام مقصد تنظیم‌شده، method، status، زمان تا دریافت header و نوع خطای ارسال در صورت وقوع. حداکثر ۱۶ خلاصه در هر رویداد ثبت می‌شود.

در زنجیرهٔ سه‌سرویسی، یک درخواست موفق سه رویداد دارد، یکی در هر سرویس؛ `trace.id` و correlation مشترک‌اند و `span.id` هر سرویس متفاوت است. exceptionهای یک درخواست را با trace مقایسه کنید؛ تعداد رویدادهای سرویس‌های مختلف به معنای ثبت دوبارهٔ همان درخواست در یک سرویس نیست.

## غنی‌سازی و حفظ اطلاعات حساس

فیلدهای مرسوم زیر وجود دارند:

| اطلاعات | فیلد |
| --- | --- |
| زمان استاندارد UTC | `@timestamp` و `event.created` |
| هویت سرویس و نسخه | `service.name`، `service.version`، `service.type` |
| محیط و instance | `service.environment` و `service.node.name` |
| میزبان و سیستم‌عامل | `host.name`، `host.os.*` و `host.architecture` |
| فرآیند و thread تولیدکننده | `process.pid`، `process.name` و `process.thread.*` |
| context ساخت‌یافته | `log.logger`، message template و `LogContext` |
| trace توزیع‌شده | `trace.id` و `span.id` |
| هویت درخواست و correlation | `http.request.id` و `labels.CorrelationId` |
| HTTP و مدت | `http.request.method`، `http.response.status_code`، `url.path` و `event.duration` |
| نتیجه و شناسهٔ رویداد | `event.outcome`، `event.action`، `event.id` و `event.dataset` |
| exception در صورت وجود | `error.type`، `error.message` و `error.stack_trace` |

trace، span و thread هنگام تولید رویداد گرفته می‌شوند؛ formatter عمداً آن‌ها را از thread پس‌زمینهٔ Async sink نمی‌خواند. `event.duration` مطابق ECS بر حسب نانوثانیه است. نسخهٔ سرویس از `Service:Version` یا informational version اسمبلی می‌آید؛ `Service__Version` می‌تواند آن را override کند.

`X-Correlation-ID` ورودی فقط اگر یک مقدار، حداکثر ۶۴ کاراکتر و شامل حروف/اعداد ASCII و `-_.` باشد پذیرفته می‌شود؛ در غیر این صورت شناسهٔ جدید ساخته می‌شود. این شناسه به پاسخ و HttpClient خروجی منتقل می‌شود. انتقال استاندارد W3C `traceparent` نیز توسط ASP.NET Core و HttpClient انجام می‌شود.

request/response body، Authorization، Cookie، query string، IP و هویت کاربر به‌طور خودکار لاگ نمی‌شوند. `url.path` الگوی route است و برای مسیر تطبیق‌نیافته مقدار `[unmatched]` دارد؛ مقادیر شناسه‌ای URL وارد لاگ نمی‌شوند. جزئیات arbitrary مربوط به `Exception.Data` نیز destructure نمی‌شوند. متن exception همچنان می‌تواند حاوی دادهٔ حساسِ تولیدشده توسط کد آینده باشد؛ قراردادن secret یا اطلاعات بانکی در متن exception مجاز نیست.

## صف، ماندگاری و جلوگیری از تکرار

Async sink صف محدود ۱۰٬۰۰۰ رویدادی با `blockWhenFull=true` دارد. در پرشدن صف، تولیدکننده منتظر می‌ماند؛ رویدادها به‌صورت پیش‌فرض دور ریخته نمی‌شوند. در shutdown صحیح، `CloseAndFlushAsync` صف را تخلیه می‌کند. صف درون‌حافظه‌ای در crash سخت یا kill اجباری ماندگار نیست.

درایور هر سرویس صریحاً `json-file` است، حتی اگر پیش‌فرض Docker Desktop از نوع `local` باشد. هر فایل حداکثر 10MB و هر سرویس حداکثر پنج فایل دارد. Filebeat فایل‌های جاری و rotate‌شده را با filestream و fingerprint می‌خواند، wrapper مربوط به Docker را جدا و JSON داخلی را با `expand_keys` باز می‌کند. فایل‌نویسی در اپلیکیشن انجام نمی‌شود.

Filebeat فقط `event.dataset=paymentagent.application` را ارسال می‌کند؛ لاگ‌های خود Filebeat یا Elasticsearch دوباره وارد چرخهٔ ارسال نمی‌شوند. هیچ Docker socket در اختیار Filebeat قرار ندارد. فایل‌های لاگ به‌صورت read-only mount شده‌اند. Filebeat برای خواندن فایل‌های root کانتینر با UID صفر، بدون capability، با filesystem فقط‌خواندنی و `no-new-privileges` اجرا می‌شود. `--strict.perms=false` برای bind mount تنظیمات روی Windows است.

registry و disk queue مربوط به Filebeat در named volume مستقل نگهداری می‌شوند؛ disk queue حداکثر 512MB است. شناسهٔ یکتای تولیدشدهٔ `event.id` به `@metadata._id` منتقل می‌شود تا retry ارسال همان رویداد، سند جدیدی در همان index نسازد.

این طراحی تضمین exactly-once سراسری نیست: قطع طولانی Elasticsearch همراه با پرشدن صف و rotate‌شدن فایل‌های هنوزخوانده‌نشده می‌تواند به ازدست‌رفتن داده منجر شود؛ retry پس از rollover نیز ممکن است در index دیگری سندی با همان شناسه بسازد. مدت و ظرفیت نگهداری باید با نرخ واقعی لاگ متناسب شوند.

## Elasticsearch و نگهداری

`observability/elasticsearch/setup.sh` یک ILM policy با rollover روزانه یا رسیدن primary shard به 1GB، و حذف index پس از هفت روز ایجاد می‌کند. write alias برابر `paymentagent-logs` است. یک shard و صفر replica برای توسعهٔ تک‌نودی انتخاب شده‌اند.

index template نوع timestamp، duration، status و سایر فیلدهای اصلی ECS را مشخص می‌کند. `labels` و `metadata` از نوع `flattened` هستند و برای جلوگیری از رشد بدون کنترل mapping، سقف تعداد فیلدها ۱٬۰۰۰ است. setup خودکار template و ILM در Filebeat خاموش است تا به‌جای alias تعریف‌شده، data stream پیش‌فرض Filebeat ساخته نشود.

داده‌های Elasticsearch، Kibana و Filebeat named volume مستقل دارند. `docker compose down` آن‌ها را پاک نمی‌کند.

این Compose مخصوص توسعهٔ محلی است: Kibana فقط روی loopback منتشر می‌شود، Elasticsearch پورت میزبان ندارد و security آن در این محیط خاموش است. برای استقرار خارج از محیط توسعه باید TLS، احراز هویت و API key محدود مخصوص Filebeat، کنترل دسترسی Kibana و سیاست نگهداری مناسب محیط برقرار شوند.

## تست و نگهداری کد

```powershell
python scripts/logging-smoke.py
python scripts/observability-smoke.py
```

تست اول باینری‌های Release را اجرا می‌کند و یک رویداد در هر درخواست برای تمام سرویس‌های HTTP، JSON و ECS، عدم وجود exception در موفقیت، وجود exception در خطا، 404، correlation و trace سه‌مرحله‌ای و حذف داده‌های حساس درخواست را بررسی می‌کند. برای خطای 500 و خطای پس از ارسال header، یک کپی موقت PublicApi در `artifacts/` می‌سازد و endpointهای آزمایشی را فقط به همان کپی اضافه می‌کند؛ هیچ endpoint خطاساز در سرویس‌های اصلی وجود ندارد.

تست دوم کل Compose را اجرا، تنظیمات و خروجی Filebeat را بررسی و data view را ایجاد می‌کند. سپس وجود لاگ واقعی هر ۱۳ سرویس در Elasticsearch، یک رویداد در هر سرویس، exceptionهای خطای بانک A و سلامت بانک B را assert می‌کند. اگر stack از قبل اجراست:

```powershell
python scripts/observability-smoke.py --no-start
```

فایل‌های اصلی لاگ در `observability/dotnet/` هستند و نسخهٔ یکسان آن‌ها در پوشهٔ `Observability/` هر سرویس نگهداری می‌شود تا build context مستقل بماند؛ هیچ shared project یا ProjectReference اضافه نشده است. پس از تغییر templateها:

```powershell
powershell -NoProfile -File scripts/sync-observability.ps1
powershell -NoProfile -File scripts/sync-observability.ps1 -Check
```

تست بانکی `scripts/smoke.ps1` فقط سرویس‌های برنامه را بالا می‌آورد؛ مستقل‌بودن برنامه از وضعیت Elastic حفظ می‌شود. تست اختصاصی observability مسئول اعتبارسنجی زنجیرهٔ جمع‌آوری است.

## نتیجهٔ اعتبارسنجی

در تاریخ 2026-12-07، با .NET SDK 10 و Docker Desktop در حالت Linux containers، بررسی‌های زیر اجرا و موفق شدند:

| بررسی | نتیجه |
| --- | --- |
| Build حالت Release هر ۱۳ Solution و ساخت هر ۱۳ image برنامه | موفق؛ buildهای .NET بدون خطا و هشدار |
| تنظیمات Compose ریشه، ۱۳ Compose مستقل و پروفایل `infra` | معتبر |
| `python scripts/local-smoke.py` | موفق؛ مسیرهای بانکی، خطاهای قرارداد و timeout |
| `python scripts/logging-smoke.py` | موفق؛ یک رویداد در هر درخواست، ECS، correlation، حریم خصوصی، 500 و خطای پس از header |
| `scripts/smoke.ps1` و `scripts/standalone-smoke.ps1` | موفق؛ اجرای یکپارچه و مستقل، خرابی و بازیابی بانک A و استقلال B |
| توقف صحیح Worker | موفق؛ پیام توقف JSON و تخلیهٔ Async sink |
| `scripts/sync-observability.ps1 -Check` و بررسی dependencyها | نسخه‌های کد هماهنگ؛ فقط sinkهای Console و Async |
| پارس نمونهٔ واقعی Docker با Filebeat 9.2.2 | موفق؛ container parser، گسترش JSON، فیلتر dataset و انتقال شناسه |
| `docker compose up -d --no-build --wait --wait-timeout 600` | موفق؛ ۱۲ سرویس وب و Elasticsearch، Kibana و Filebeat سالم؛ Worker در حال اجرا و setup با خروج صفر |
| `python scripts/observability-smoke.py --no-start` | موفق؛ تنظیمات و اتصال Filebeat، ILM، data view، سه رویداد هم‌trace، یک exception در هر سرویس خطادار و جست‌وجوی هر ۱۳ سرویس |

شناسهٔ سندهای واقعی Elasticsearch با `event.id` برابر بود. در پاسخ‌های بدون exception، فیلد `error` وجود نداشت و خطای وابستگی همراه با `error.type` و stack trace ذخیره شد. شبیه‌ساز بانک A پس از تست بازیابی شد و کل stack روشن باقی ماند.

در image رسمی Kibana 9.2.2 مسیر Node برابر `/usr/share/kibana/node/glibc-217/bin/node` است؛ healthcheck و فرمان setup از همین مسیر استفاده می‌کنند. تست خروجی Filebeat در این محیط حدود ۱۶ ثانیه طول کشید؛ timeout بررسی سلامت ۴۵ ثانیه است و تست‌ها data path موقت جداگانه دارند.

اعتبارسنجی Kibana از طریق API سلامت و ایجاد data view انجام شد. بررسی تصویری Discover در مرورگر داخلی به timeout خورد. سرویس‌های اختیاری Redis، Kafka و PostgreSQL فقط از نظر تنظیمات Compose بررسی شدند و در این اعتبارسنجی اجرا نشدند.

## Git محلی و مقصد GitHub

شاخهٔ محلی `main` و مقصد زیر تنظیم شده‌اند:

```text
https://github.com/khojastedev-bit/PaymentAgent.git
```

بررسی خواندن مقصد با `git ls-remote origin` موفق بود. فایل‌های `.env`، کلیدها، لاگ‌ها، خروجی build و پوشهٔ `artifacts/` در Git نادیده گرفته می‌شوند؛ credential یا token داخل تنظیمات پروژه قرار ندارد. مرحلهٔ نخست observability در کامیت محلی `2e9ad6a` ثبت شد. انتشار مخزن و پایپلاین‌های مستقل پنج‌محیطی در فاز بعد با درخواست کاربر انجام می‌شود؛ راهنما در [CI-CD.md](CI-CD.md) است.

```powershell
git status --short
git log -1 --oneline
git remote -v
```
