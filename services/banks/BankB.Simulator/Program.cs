using PaymentAgent.Observability;
using Serilog;

var bootstrapConfiguration = new ConfigurationBuilder().AddEnvironmentVariables().Build();
Log.Logger = ServiceLogging.Configure(new LoggerConfiguration(), bootstrapConfiguration, "BankB.Simulator",
    Environment.GetEnvironmentVariable("DOTNET_ENVIRONMENT") ?? "Production").CreateBootstrapLogger();

try
{
    var builder = WebApplication.CreateBuilder(args);
    builder.Logging.ClearProviders();
    builder.Services.AddSerilog((_, logger) =>
        ServiceLogging.Configure(logger, builder.Configuration, "BankB.Simulator", builder.Environment.EnvironmentName));
    builder.Services.AddHttpContextAccessor();
    builder.Services.AddTransient<CorrelationHandler>();
    var app = builder.Build();
    app.UseMiddleware<ExceptionLoggingMiddleware>();

    app.MapGet("/healthz", () => Results.Ok(new { status = "healthy" }));

    app.MapGet("/mock/status", () => Results.Ok(new { available = true }));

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
