using PaymentAgent.Observability;
using Serilog;

Log.Logger = ServiceLogging.Configure(new LoggerConfiguration(), "PolicyManagement",
    Environment.GetEnvironmentVariable("DOTNET_ENVIRONMENT") ?? "Production").CreateBootstrapLogger();

try
{
    var builder = WebApplication.CreateBuilder(args);
    builder.Logging.ClearProviders();
    builder.Services.AddSerilog((_, logger) =>
        ServiceLogging.Configure(logger, "PolicyManagement", builder.Environment.EnvironmentName));
    builder.Services.AddHttpContextAccessor();
    builder.Services.AddTransient<CorrelationHandler>();
    var app = builder.Build();
    app.UseMiddleware<ExceptionLoggingMiddleware>();

    app.MapGet("/healthz", () => Results.Ok(new { status = "healthy" }));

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
