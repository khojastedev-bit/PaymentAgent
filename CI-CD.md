# پایپلاین‌های مستقل PaymentAgent

هر یک از ۱۳ سرویس در صفحهٔ Actions یک workflow مستقل با نام پروژهٔ خودش دارد. فایل‌های ورودی در `.github/workflows/<service>.yml` هستند و مراحل مشترک در `_service-pipeline.yml` نگهداری می‌شوند. تغییر یک سرویس، پایپلاین همان سرویس را اجرا می‌کند؛ تغییر تنظیمات مشترک CI، Compose ریشه یا templateهای لاگ، سرویس‌های تحت‌تأثیر را دوباره بررسی می‌کند.

این فاز فقط build، تست image، انتشار image و تنظیم محیط‌ها را انجام می‌دهد. هیچ فرمان SSH، Kubernetes یا استقرار روی سرور اجرا نمی‌شود و manifest خروجی صریحاً `deployed: false` دارد.

## محیط‌ها

| محیط GitHub | `DOTNET_ENVIRONMENT` | نحوهٔ اجرا | انتشار در GHCR |
| --- | --- | --- | --- |
| `local` | `Local` | Pull Request یا اجرای دستی از هر شاخه | خیر؛ فقط build و تست |
| `develop` | `Development` | push روی `develop` یا اجرای دستی از `main`/`develop` | بله |
| `stage` | `Staging` | push روی `main` یا اجرای دستی از `main` | بله |
| `Preproduction` | `Preproduction` | فقط اجرای دستی از `main` | بله |
| `Production` | `Production` | فقط اجرای دستی از `main` | بله |

`local` در Actions به معنای اعتبارسنجی بدون انتشار است؛ runner گیت‌هاب روی رایانهٔ شما deploy نمی‌کند. در این فاز شاخهٔ جدیدی ساخته نمی‌شود؛ محیط `develop` را می‌توان با اجرای دستی از `main` نیز استفاده کرد.

پنج Environment در تنظیمات GitHub با همین حروف کوچک و بزرگ تعریف می‌شوند. متغیر غیرمحرمانهٔ `DOTNET_ENVIRONMENT` برای هر کدام ثبت می‌شود. محدودیت شاخه‌ها هم در تنظیمات GitHub و هم در اسکریپت CI بررسی می‌شود. برای Preproduction و Production اجرای خودکار انتشار مجاز نیست. هنگام افزودن استقرار واقعی، تأییدکنندگان و مجوزهای زیرساخت باید بر اساس تیم و مقصد استقرار تنظیم شوند؛ در این فاز هیچ credential استقراری وجود ندارد.

GitHub ممکن است اجرای مرتبط با Environment را در بخش Deployments نمایش دهد؛ این workflow صرفاً image تولید می‌کند و به هیچ محیط اجرایی متصل نیست.

## مراحل هر پروژه

1. بررسی نام سرویس، محیط، شاخه، نوع event و هماهنگی متغیر محیط GitHub با `ci/environments.json`.
2. تست سیاست انتشار و هماهنگی templateهای observability.
3. restore و build حالت Release با SDK خانوادهٔ .NET 10.
4. ساخت image با Dockerfile مستقل همان پروژه؛ ثبت commit SHA در نسخهٔ سرویس و OCI labelها.
5. اجرای همان image بدون شبکهٔ خارجی، بررسی آمادگی، JSON/ECS، نام سرویس، محیط، نسخه و shutdown صحیح.
6. برای سرویس‌های HTTP، بررسی یک لاگ برای پاسخ‌های 200 و 404؛ برای ACLها و BankIntegration، بررسی یک لاگ شامل exception هنگام قطع وابستگی. برای Worker، بررسی تخلیهٔ لاگ توقف.
7. پس از موفقیت تست، انتشار همان image تست‌شده در GHCR و ثبت digest در manifest.

Pull Requestها و محیط local فقط `contents: read` دارند؛ مجوز `packages: write` به job انتشار اختصاص دارد. هیچ `pull_request_target`، PAT ذخیره‌شده یا credential سرور در workflowها استفاده نمی‌شود. احراز هویت GHCR با `GITHUB_TOKEN` کوتاه‌عمر همان run انجام می‌شود. نسخهٔ actionها با commit SHA کامل تثبیت شده و Dependabot برای پیشنهاد به‌روزرسانی آن‌ها تنظیم شده است.

tag خروجی برای هر اجرای موفق یکتا است:

```text
ghcr.io/khojastedev-bit/paymentagent/public-api:sha-<commit>-<run-id>-<attempt>
```

artifact کوچک `image.json` شامل سرویس، محیط، commit، شناسهٔ run و `immutable_reference` با قالب `image@sha256:...` است. هنگام پیاده‌سازی استقرار، این digest مرجع انتخاب image خواهد بود. tag شناور `latest` یا tag مشترک بین محیط‌ها تولید نمی‌شود. تنظیم محیط در زمان اجرای کانتینر اعمال می‌شود و داخل image bake نمی‌شود.

## اجرای دستی

در مخزن، **Actions → نام پروژه → Run workflow** را باز کنید، شاخه و یکی از پنج محیط را انتخاب کنید. برای Preproduction و Production شاخهٔ `main` الزامی است. نتیجه و آدرس image در Summary و artifact همان run قرار می‌گیرند.

برای مثال، تغییر `services/PublicApi/` روی `main` فقط پایپلاین PublicApi را برای stage اجرا می‌کند. Pull Request همان تغییر فقط build و تست PublicApi را انجام می‌دهد و چیزی منتشر نمی‌کند.

## اجرای محلی با تنظیم محیط

فایل‌های `environments/<environment>/.env.example` فقط تنظیمات عمومی محیط را دارند. Compose ریشه و تمام Composeهای مستقل، هر دو متغیر `DOTNET_ENVIRONMENT` و `ASPNETCORE_ENVIRONMENT` را از همین مقدار دریافت می‌کنند؛ پیش‌فرض اجرای محلی `Local` است.

```powershell
docker compose --env-file environments/local/.env.example config --quiet
docker compose --env-file environments/local/.env.example up --build -d --wait --wait-timeout 600
```

برای بررسی تنظیمات stage بدون استقرار:

```powershell
docker compose --env-file environments/stage/.env.example config
```

Secretهای واقعی باید هنگام استقرار از secret store یا GitHub Environment Secrets فراهم شوند؛ فایل نمونه حاوی secret نیست. تنظیمات Elastic موجود مخصوص توسعهٔ محلی است و این تغییر، آن را برای محیط عملیاتی منتشر نمی‌کند.

## نگهداری و بررسی

فهرست پروژه‌ها در `ci/services.json` و سیاست محیط‌ها در `ci/environments.json` است. افزودن سرویس جدید به catalog و workflow مستقل نیاز دارد. بررسی CI تطبیق catalog با پروژه‌های واقعی را اجباری می‌کند.

```powershell
python scripts/ci-policy-smoke.py
python scripts/configure-github-environments.py --check
```

اسکریپت دوم از credential موجود Git Credential Manager یا متغیر `GH_TOKEN`/`GITHUB_TOKEN` استفاده می‌کند؛ هیچ tokenی چاپ یا در فایل نوشته نمی‌شود. برای ساخت یا هماهنگ‌کردن محیط‌های همین مخزن:

```powershell
python scripts/configure-github-environments.py --apply
```

در شبکهٔ دارای پراکسی، `--proxy http://<host>:<port>` قابل استفاده است. URL پراکسی شرکت داخل workflowهای GitHub قرار نمی‌گیرد؛ runnerهای GitHub تنظیم شبکهٔ مستقل دارند.

## اعتبارسنجی این فاز

در تاریخ 2026-12-07، قبل از انتشار کد، بررسی‌های زیر موفق شدند:

| بررسی | نتیجه |
| --- | --- |
| `actionlint` نسخهٔ 1.7.12 | هر ۱۳ workflow و workflow مشترک معتبر |
| `python scripts/ci-policy-smoke.py` | جداسازی PR، محدودیت شاخه، اجرای دستی محیط‌های بالاتر و تشخیص ناسازگاری متغیر محیط |
| `docker compose config` | Compose ریشه و هر ۱۳ Compose مستقل معتبر |
| تنظیم محیط‌های Compose | مقادیر هر دو متغیر .NET برای هر ۱۳ سرویس در هر پنج محیط بررسی شد |
| Docker build با نسخهٔ سرویس برابر commit SHA | هر ۱۳ image موفق |
| تست imageهای واقعی | هر ۱۳ سرویس در Staging و PublicApi در چهار محیط دیگر؛ JSON/ECS، نسخه، request logging و shutdown موفق |
| تنظیم GitHub با API | هر پنج Environment، متغیر محیط و سیاست شاخه ساخته و مقدار متغیرها بازخوانی شد |

اجرای Actions روی GitHub پس از push از صفحهٔ Actions قابل مشاهده است؛ نتیجهٔ build محلی جایگزین نتیجهٔ runner گیت‌هاب نیست.
