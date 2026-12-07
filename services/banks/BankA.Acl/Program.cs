using System.Text.Json;
using PaymentAgent.Observability;
using Serilog;

var bootstrapConfiguration = new ConfigurationBuilder().AddEnvironmentVariables().Build();
Log.Logger = ServiceLogging.Configure(new LoggerConfiguration(), bootstrapConfiguration, "BankA.Acl",
    Environment.GetEnvironmentVariable("DOTNET_ENVIRONMENT") ?? "Production").CreateBootstrapLogger();

try
{
    var builder = WebApplication.CreateBuilder(args);
    builder.Logging.ClearProviders();
    builder.Services.AddSerilog((_, logger) =>
        ServiceLogging.Configure(logger, builder.Configuration, "BankA.Acl", builder.Environment.EnvironmentName));
    builder.Services.AddHttpContextAccessor();
    builder.Services.AddTransient<CorrelationHandler>();
    builder.Services.AddHttpClient("simulator", client =>
    {
        client.Timeout = TimeSpan.FromSeconds(2);
    }).RemoveAllLoggers()
        .AddHttpMessageHandler<CorrelationHandler>()
        .ConfigurePrimaryHttpMessageHandler(() => new HttpClientHandler { AllowAutoRedirect = false });
    var app = builder.Build();
    app.UseMiddleware<ExceptionLoggingMiddleware>();

    app.MapGet("/healthz", () => Results.Ok(new { status = "healthy" }));

    app.MapGet("/internal/status", async (IConfiguration configuration, IHttpClientFactory clients,
        CancellationToken cancellationToken) =>
    {
        if (!Uri.TryCreate(configuration["Simulator:BaseUrl"], UriKind.Absolute, out var baseAddress)
            || (baseAddress.Scheme != Uri.UriSchemeHttp && baseAddress.Scheme != Uri.UriSchemeHttps))
        {
            throw new DependencyUnavailableException();
        }

        try
        {
            using var client = clients.CreateClient("simulator");
            using var response = await client.GetAsync(new Uri(baseAddress, "/mock/status"), cancellationToken);
            response.EnsureSuccessStatusCode();
            var status = await response.Content.ReadFromJsonAsync<SimulatorStatus>(cancellationToken);
            if (status?.Code != "00")
            {
                throw new DependencyUnavailableException();
            }

            return Results.Ok(new { bankCode = "bank-a", status = "available" });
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

internal sealed record SimulatorStatus(string? Code);
