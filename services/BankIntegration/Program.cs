using System.Text.Json;
using PaymentAgent.Observability;
using Serilog;

var bootstrapConfiguration = new ConfigurationBuilder().AddEnvironmentVariables().Build();
Log.Logger = ServiceLogging.Configure(new LoggerConfiguration(), bootstrapConfiguration, "BankIntegration",
    Environment.GetEnvironmentVariable("DOTNET_ENVIRONMENT") ?? "Production").CreateBootstrapLogger();

try
{
    var builder = WebApplication.CreateBuilder(args);
    builder.Logging.ClearProviders();
    builder.Services.AddSerilog((_, logger) =>
        ServiceLogging.Configure(logger, builder.Configuration, "BankIntegration", builder.Environment.EnvironmentName));
    builder.Services.AddHttpContextAccessor();
    builder.Services.AddTransient<CorrelationHandler>();
    builder.Services.AddHttpClient("acl", client =>
    {
        client.Timeout = TimeSpan.FromSeconds(4);
    }).RemoveAllLoggers()
        .AddHttpMessageHandler<CorrelationHandler>()
        .ConfigurePrimaryHttpMessageHandler(() => new HttpClientHandler { AllowAutoRedirect = false });
    var banks = builder.Configuration.GetSection("Banks").Get<Dictionary<string, string>>()
        ?? new Dictionary<string, string>();
    var app = builder.Build();
    app.UseMiddleware<ExceptionLoggingMiddleware>();

    app.MapGet("/healthz", () => Results.Ok(new { status = "healthy" }));

    app.MapGet("/internal/banks/{bankCode}/status", async (string bankCode, IHttpClientFactory clients,
        CancellationToken cancellationToken) =>
    {
        if (!banks.TryGetValue(bankCode, out var configuredAddress))
        {
            return Results.NotFound(new { error = "Unknown bank." });
        }

        if (!Uri.TryCreate(configuredAddress, UriKind.Absolute, out var baseAddress)
            || (baseAddress.Scheme != Uri.UriSchemeHttp && baseAddress.Scheme != Uri.UriSchemeHttps))
        {
            throw new DependencyUnavailableException();
        }

        try
        {
            using var client = clients.CreateClient("acl");
            using var response = await client.GetAsync(new Uri(baseAddress, "/internal/status"), cancellationToken);
            response.EnsureSuccessStatusCode();
            var status = await response.Content.ReadFromJsonAsync<BankStatus>(cancellationToken);
            if (status is null || status.BankCode != bankCode || status.Status is not ("available" or "unavailable"))
            {
                throw new DependencyUnavailableException();
            }

            return Results.Ok(status);
        }
        catch (Exception exception) when (exception is HttpRequestException or JsonException or NotSupportedException
            || exception is OperationCanceledException && !cancellationToken.IsCancellationRequested)
        {
            throw new DependencyUnavailableException(exception);
        }
    });

    await app.RunAsync();
}
catch (Exception exception)
{
    Log.Fatal(exception, "Service terminated unexpectedly");
    Environment.ExitCode = 1;
}
finally
{
    await Log.CloseAndFlushAsync();
}

internal sealed record BankStatus(string? BankCode, string? Status);
