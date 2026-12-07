# PaymentAgent — اسکلت توسعه

این monorepo شامل ۱۳ سرویس مستقل بر پایهٔ .NET 10 LTS است. هر پوشه یک Solution با فرمت `.slnx` و دقیقاً یک پروژهٔ اجرایی دارد. نسخهٔ قبلی در پوشه تثبیت نشده بود؛ .NET 10 مطابق درخواست انتخاب شد. Docker از tag مشخص `10.0-noble` استفاده می‌کند که به‌روزرسانی‌های نگهداری خانوادهٔ 10.0 را دریافت می‌کند. هیچ Solution سراسری، ProjectReference یا بستهٔ مشترک قرارداد وجود ندارد.

این فاز فقط liveness و مسیر تشخیصی فقط‌خواندنی بانک‌ها را اجرا می‌کند. هیچ پرداخت، برداشت، انتقال، callback، موجودی، سفارش، مسیریابی تجاری، failover، تسویه، احراز هویت یا صدور توکن پیاده نشده است.

لاگ هر ۱۳ سرویس با Serilog، فقط با sinkهای Async و Console، به‌صورت JSON سازگار با ECS تولید می‌شود. Compose ریشه علاوه بر سرویس‌های برنامه، Elasticsearch، Kibana و Filebeat را هم اجرا می‌کند. راهنمای قرارداد لاگ، تضمین یک رویداد برای هر درخواست، نگهداری داده و تست‌ها در [OBSERVABILITY.md](OBSERVABILITY.md) است.

برای هر سرویس یک GitHub Actions مستقل با پنج محیط `local`، `develop`، `stage`، `Preproduction` و `Production` وجود دارد. build، تست کانتینر و انتشار image در GHCR در [CI-CD.md](CI-CD.md) مستند شده‌اند؛ استقرار روی سرور به فاز بعد موکول شده است. پیش‌فرض محیط Compose محلی `Local` است.

## ساختار و مسئولیت‌ها

| مسیر زیر `services/` | مسئولیت این فاز |
| --- | --- |
| `PublicApi` | Minimal API ورودی؛ فقط liveness |
| `AdminWeb` | Blazor Web App با رندر سمت سرور؛ نام سرویس و «اسکلت توسعه» |
| `OrderManagement` | اسکلت مدیریت سفارش؛ فقط liveness |
| `PolicyManagement` | اسکلت مدیریت سیاست؛ فقط liveness |
| `Common` | سرویس مستقل قابلیت‌های عمومی آینده؛ فقط liveness، کتابخانهٔ مشترک نیست |
| `Notification` | اسکلت اعلان؛ فقط liveness |
| `IdentityProvider` | placeholder هویت؛ فقط liveness |
| `JobsAndReporting` | Worker با Generic Host؛ ثبت شروع و توقف، بدون HTTP یا Job |
| `BankIntegration` | نگاشت کد بانک به ACL تنظیم‌شده و دریافت وضعیت یکسان |
| `banks/BankA.Acl` | تبدیل قرارداد وضعیت بانک A به قرارداد ACL |
| `banks/BankB.Acl` | تبدیل قرارداد وضعیت بانک B به قرارداد ACL |
| `banks/BankA.Simulator` | شبیه‌ساز مستقل با قرارداد اختصاصی A |
| `banks/BankB.Simulator` | شبیه‌ساز مستقل با قرارداد اختصاصی B |

در هر پوشه، فایل‌های `<Service>.slnx`، `<Service>.csproj`، `Program.cs`، `Dockerfile`، `.dockerignore` و `compose.yaml` قرار دارند. همهٔ فایل‌های لازم برای build در همان پوشه‌اند؛ می‌توان پوشه را جداگانه کپی و اجرا کرد. Worker علاوه بر این‌ها `Worker.cs` و AdminWeb پوشهٔ `Components/` دارد.

```mermaid
flowchart LR
    PublicApi -. "فاز بعد" .-> OrderManagement
    OrderManagement -. "فاز بعد" .-> BankIntegration
    BankIntegration --> A[BankA.Acl]
    BankIntegration --> B[BankB.Acl]
    A --> SA[BankA.Simulator]
    B --> SB[BankB.Simulator]
```

خطوط پیوسته، HTTP تشخیصی پیاده‌شده‌اند؛ خطوط نقطه‌چین فقط معماری هدف را نشان می‌دهند. OrderManagement در این فاز هیچ سرویس دیگری را فراخوانی نمی‌کند؛ در فاز بعد فقط BankIntegration را خواهد شناخت.

## اجرای یکپارچه

پیش‌نیاز: Docker با Linux containers و Docker Compose؛ برای build محلی، .NET SDK 10. اسکریپت‌های Docker با Windows PowerShell 5.1 یا PowerShell 7 اجرا می‌شوند. دریافت imageها، بستهٔ Hosting مربوط به Worker و ابزار curl در زمان build به شبکه نیاز دارد.

از ریشه:

```powershell
docker compose config --quiet
docker compose --profile infra config --quiet
docker compose up --build -d --wait --wait-timeout 600
docker compose ps
```

فقط این پورت‌ها در Compose ریشه منتشر می‌شوند:

| سرویس | آدرس میزبان |
| --- | --- |
| PublicApi | http://127.0.0.1:5000/healthz |
| AdminWeb | http://127.0.0.1:5001/ و http://127.0.0.1:5001/healthz |
| Kibana | http://127.0.0.1:5601/ |

پورت HTTP داخل همهٔ کانتینرهای وب برنامه `8080` است. سرویس‌های داخلی، ACLها، شبیه‌سازها، Elasticsearch و زیرساخت اختیاری هیچ پورت منتشرشده‌ای ندارند. Worker نه پورت دارد نه سرور HTTP. نام‌های DNS مثل `bank-a-acl` و `bank-a-simulator` از Compose می‌آیند؛ IP ثابت یا `container_name` وجود ندارد.

تمام کانتینرهای کاربردی با کاربر non-root اجرا می‌شوند. Dockerfileهای وب خودشان curl را نصب می‌کنند و healthcheck واقعی `/healthz` دارند. این مسیر فقط زنده‌بودن فرآیند را نشان می‌دهد و هیچ وابستگی‌ای را صدا نمی‌زند. Compose برای آمادگی از healthcheck استفاده می‌کند؛ زمان انتظار ثابت برای startup وجود ندارد. وضعیت فرآیند برای Worker کافی است.

```powershell
docker compose logs jobs-and-reporting
docker compose stop jobs-and-reporting
docker compose logs jobs-and-reporting
docker compose up -d jobs-and-reporting
docker compose down
```

Generic Host در shutdown، cancellation را به Worker می‌رساند و پیام توقف صحیح ثبت می‌شود.

## اجرای مستقل

از خود پوشهٔ هر سرویس می‌توان Solution و Compose را اجرا کرد؛ به ریشه نیاز ندارند. نمونه:

```powershell
cd services/PublicApi
dotnet build PublicApi.slnx -c Release
docker compose config --quiet
docker compose up --build -d --wait
docker compose port public-api 8080
docker compose exec -T public-api curl --fail http://127.0.0.1:8080/healthz
docker compose down
```

Composeهای مستقل وب، یک پورت تصادفی روی `127.0.0.1` منتشر می‌کنند تا با اجرای ریشه تداخل نداشته باشند. `docker compose port <service> 8080` پورت اختصاص‌یافته را نشان می‌دهد. Compose مستقل Worker پورتی منتشر نمی‌کند.

```powershell
cd services/banks/BankA.Acl
docker compose up --build -d --wait
docker compose exec -T bank-a-acl curl --fail http://127.0.0.1:8080/healthz
docker compose exec -T bank-a-acl curl --include http://127.0.0.1:8080/internal/status
docker compose down
```

Compose مستقل فقط همان سرویس را اجرا می‌کند. بنابراین ACL بدون Simulator بالا می‌آید، `/healthz` برابر 200 است و `/internal/status` برابر 503 خواهد بود. BankIntegration مستقل نیز برای بانک ثبت‌شده بدون ACL، پاسخ 503 می‌دهد. اجرای هر دو زنجیرهٔ کامل با Compose ریشه انجام می‌شود.

## قرارداد HTTP تشخیصی

| سرویس | درخواست GET | پاسخ موفق |
| --- | --- | --- |
| تمام APIها و AdminWeb | `/healthz` | `200 {"status":"healthy"}` |
| BankA.Simulator | `/mock/status` | `200 {"code":"00"}` |
| BankB.Simulator | `/mock/status` | `200 {"available":true}` |
| BankA.Acl | `/internal/status` | `200 {"bankCode":"bank-a","status":"available"}` |
| BankB.Acl | `/internal/status` | `200 {"bankCode":"bank-b","status":"available"}` |
| BankIntegration | `/internal/banks/bank-a/status` | همان قرارداد یکسان ACL برای A |
| BankIntegration | `/internal/banks/bank-b/status` | همان قرارداد یکسان ACL برای B |

کد بانک ناشناخته `404 {"error":"Unknown bank."}` می‌دهد. قطع وابستگی، timeout، پاسخ HTTP ناموفق، JSON نامعتبر، فیلد مفقود یا قرارداد نامعتبر به `503 {"error":"Dependency unavailable."}` تبدیل می‌شود. آدرس داخلی یا جزئیات exception در پاسخ وجود ندارد. BankIntegration کد بانک پاسخ را هم تطبیق می‌دهد و فقط `available` یا `unavailable` را می‌پذیرد. در ACL بانک A فقط کد `00` معتبر است؛ در بانک B مقدار بولی `false` یک وضعیت معتبر `unavailable` است. شبیه‌سازهای این فاز همیشه پاسخ ثابت جدول را می‌دهند؛ هیچ معنای مالی ندارند.

هر فراخوانی با `IHttpClientFactory` انجام می‌شود: timeout مربوط به ACL دو ثانیه و BankIntegration چهار ثانیه است. retry، circuit breaker و دنبال‌کردن redirect فعال نیست. شناسهٔ بانک صرفاً کلید نگاشت تنظیم‌شده است؛ URL و hostname از درخواست دریافت نمی‌شوند. دو بانک مستقل فراخوانی می‌شوند؛ خرابی یکی بانک دیگر و liveness را مختل نمی‌کند.

| سرویس | کلید IConfiguration | متغیر محیطی | مقدار Compose ریشه |
| --- | --- | --- | --- |
| BankIntegration | `Banks:bank-a` | `Banks__bank-a` | `http://bank-a-acl:8080/` |
| BankIntegration | `Banks:bank-b` | `Banks__bank-b` | `http://bank-b-acl:8080/` |
| BankA.Acl | `Simulator:BaseUrl` | `Simulator__BaseUrl` | `http://bank-a-simulator:8080/` |
| BankB.Acl | `Simulator:BaseUrl` | `Simulator__BaseUrl` | `http://bank-b-simulator:8080/` |

پیش‌فرض‌های توسعه داخل `appsettings.json` هر سرویس قرار دارند؛ متغیرهای محیطی آن‌ها را override می‌کنند. برای افزودن نگاشت می‌توان `Banks__bank-c` تعریف کرد.

## زیرساخت اختیاری

```powershell
Copy-Item .env.example .env
docker compose --profile infra up --build -d --wait --wait-timeout 600
docker compose --profile infra ps
docker compose --profile infra down
```

فایل `.env` اختیاری است؛ `POSTGRES_PASSWORD` در Compose مقدار پیش‌فرض صریحاً محلی و غیرعملیاتی دارد. نمونه را برای هیچ محیط عملیاتی استفاده نکنید. Redis 8.2.1 با AOF، Kafka 4.0.0 تک‌نودی در حالت KRaft، و PostgreSQL 17.6 فقط زیر پروفایل `infra` اجرا می‌شوند. هر کدام healthcheck و named volume مستقل دارند و هیچ پورت میزبان ندارند. هیچ سرویس کاربردی به آن‌ها `depends_on` یا اتصال کاربردی ندارد؛ دیتابیس کاربردی، schema، migration یا topic ساخته نمی‌شود. دیتابیس پیش‌فرض PostgreSQL صرفاً متعلق به خود زیرساخت توسعه است. `down` دادهٔ volumeها را نگه می‌دارد.

## تست‌های قابل تکرار

از ریشه، پس از build و startup:

```powershell
powershell -NoProfile -File scripts/smoke.ps1
powershell -NoProfile -File scripts/standalone-smoke.ps1
```

`smoke.ps1` آمادگی Compose، دسترسی میزبان، وضعیت Worker و محدودبودن پورت‌ها را بررسی می‌کند. درخواست‌های بانکی با `docker compose exec` از داخل شبکهٔ Compose ارسال می‌شوند: A و B با 200 و کد بانک صحیح، بانک ناشناخته با 404. سپس Simulator بانک A موقتاً متوقف می‌شود؛ A باید 503، بانک B همچنان 200 و liveness مربوط به BankIntegration و ACL سالم بماند. Simulator در `finally` حتی پس از شکست assertion دوباره بالا آورده می‌شود و بازیابی A بررسی می‌شود.

`standalone-smoke.ps1` از پوشهٔ خود PublicApi و BankA.Acl، با نام پروژه‌های آزمایشی مستقل build و اجرا می‌کند؛ liveness هر دو و پاسخ 503 مربوط به ACL بدون Simulator را بررسی و کانتینرهای آزمایشی را در پایان جمع می‌کند.

برای اعتبارسنجی همهٔ Composeهای مستقل و build محلی همهٔ Solutionها:

```powershell
Get-ChildItem services -Recurse -Filter compose.yaml | ForEach-Object {
    docker compose -f $_.FullName config --quiet
    if ($LASTEXITCODE -ne 0) { throw "Invalid Compose: $($_.FullName)" }
}
Get-ChildItem services -Recurse -Filter *.slnx | ForEach-Object {
    dotnet build $_.FullName -c Release --nologo
    if ($LASTEXITCODE -ne 0) { throw "Build failed: $($_.FullName)" }
}
python scripts/local-smoke.py
```

`local-smoke.py` فقط کتابخانهٔ استاندارد Python 3 را لازم دارد. باینری‌های Release را با HTTP واقعی روی پورت‌های محلی آزاد اجرا می‌کند: liveness همهٔ سرویس‌های وب، صفحهٔ Blazor، Worker، هر دو زنجیره، 404، خرابی و بازیابی بانک A. سپس با upstream آزمایشی، JSON خراب، قرارداد ناقص/اشتباه، HTTP ناموفق و timeout را برای هر ACL و BankIntegration بررسی می‌کند و استقلال B و liveness را می‌سنجد. فرآیندهای آزمایشی در پایان متوقف می‌شوند. این تست مکمل تست شبکهٔ Docker است و جایگزین تأیید اجرای کانتینرها نیست. هیچ پروژهٔ تستی به Solutionها اضافه نشده است.

## نتیجهٔ اعتبارسنجی اسکلت اولیه

در تاریخ 2026-12-06، با SDK محلی `10.0.404` و Docker Desktop با Linux containers این بررسی‌ها واقعاً اجرا شدند:

این جدول مربوط به اسکلت قبل از افزودن Elastic است؛ نتایج تغییرات لاگ در انتهای `OBSERVABILITY.md` ثبت می‌شوند.

| بررسی | نتیجه |
| --- | --- |
| `dotnet build <service>.slnx -c Release` برای هر ۱۳ Solution | موفق؛ صفر خطا و صفر هشدار |
| `docker compose config --quiet` در ریشه و برای هر ۱۳ Compose مستقل | موفق |
| `docker compose --profile infra config --quiet` | موفق |
| `docker compose up --build -d --wait --wait-timeout 180` | موفق؛ ۱۲ سرویس HTTP سالم و Worker در حال اجرا |
| `powershell -NoProfile -File scripts/smoke.ps1` | موفق؛ پورت‌های میزبان، دو بانک، 404، خرابی A، استقلال B، liveness و بازیابی A |
| `powershell -NoProfile -File scripts/standalone-smoke.ps1` | موفق؛ PublicApi و BankA.Acl از پوشهٔ خودشان، ACL بدون Simulator با 503 |
| `python scripts/local-smoke.py` | موفق؛ همهٔ سرویس‌ها و خطاهای JSON، قرارداد، HTTP و timeout |
| `docker compose stop jobs-and-reporting` و بررسی logs | موفق؛ پیام `stopped gracefully` ثبت و Worker دوباره راه‌اندازی شد |

دانلود اولیهٔ NuGet روی میزبان timeout داشت؛ restore مربوط به Worker با فرمان زیر از feed عمومی مایکروسافت انجام شد و سپس build محلی موفق بود. build نهایی Docker با منبع پیش‌فرض NuGet موفق شد:

```powershell
dotnet restore services/JobsAndReporting/JobsAndReporting.slnx --source https://pkgs.dev.azure.com/dnceng/public/_packaging/dotnet-public/nuget/v3/index.json --disable-parallel --nologo -v minimal
```

دریافت اولیهٔ curl از مخزن HTTP اوبونتو با 503 شکست خورد؛ Dockerfileهای نهایی از مخازن HTTPS استفاده می‌کنند و build کامل پس از این اصلاح موفق بود. پس از تست، Simulator بانک A بازیابی شده، کانتینرهای آزمایشی مستقل جمع شده‌اند و ۱۳ کانتینر ریشه روشن مانده‌اند. PublicApi روی پورت 5000 و AdminWeb روی 5001 در دسترس‌اند.

محدودیت بررسی: سرویس‌های اختیاری `infra` فقط با `compose config` اعتبارسنجی شدند؛ فرمان راه‌اندازی پروفایل `infra` و سلامت زمان اجرای Redis، Kafka و PostgreSQL بررسی نشده‌اند. build تازه همچنان به دسترسی شبکه به registry، مخازن HTTPS اوبونتو و NuGet نیاز دارد.

## افزودن بانک سوم و ادامهٔ توسعه

1. پوشه‌های مستقل `services/banks/BankC.Simulator` و `services/banks/BankC.Acl` با همان فرمت Solution، Dockerfile و Compose مستقل بسازید.
2. قرارداد اختصاصی بانک C را فقط در ACL خودش به قرارداد وضعیت یکسان تبدیل کنید.
3. دو سرویس را در Compose ریشه ثبت و `Simulator__BaseUrl` را روی DNS شبیه‌ساز C تنظیم کنید.
4. نگاشت `Banks__bank-c` در BankIntegration را به DNS مربوط به ACL جدید اضافه کنید؛ BankIntegration همچنان به Simulator دسترسی مستقیم ندارد.
5. تست وضعیت، خطا و استقلال بانک جدید را به smoke test اضافه کنید. در این فاز assertion تعداد سرویس‌ها در `smoke.ps1` نیز به تعداد جدید به‌روز شود. تغییری در OrderManagement لازم نیست.

IPG و قابلیت‌های پرداخت داخل هر بانک، دیتابیس اختصاصی سرویس‌ها، DW، HybridCache و جزئیات IDP برای تصمیم‌گیری یا پیاده‌سازی فازهای بعد هستند. مدل دامنه، EF Core، repository، CQRS، MediatR، Kafka producer/consumer و زمان‌بندی Job عمداً وارد این اسکلت نشده‌اند. هیچ داده، شناسه یا credential واقعی بانکی در پروژه وجود ندارد. endpointهای داخلی در این فاز احراز هویت ندارند و فقط برای محیط توسعه در شبکهٔ Compose هستند.
