using JobsAndReporting;
using PaymentAgent.Observability;
using Serilog;

Log.Logger = ServiceLogging.Configure(new LoggerConfiguration(), "JobsAndReporting",
    Environment.GetEnvironmentVariable("DOTNET_ENVIRONMENT") ?? "Production").CreateBootstrapLogger();

try
{
    var builder = Host.CreateApplicationBuilder(args);
    builder.Logging.ClearProviders();
    builder.Services.AddSerilog((_, logger) =>
        ServiceLogging.Configure(logger, "JobsAndReporting", builder.Environment.EnvironmentName));
    builder.Services.AddHostedService<Worker>();

    await builder.Build().RunAsync();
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
