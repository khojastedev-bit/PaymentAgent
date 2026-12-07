using System.Diagnostics;
using System.Reflection;
using Elastic.CommonSchema;
using Elastic.CommonSchema.Serilog;
using Serilog;
using Serilog.Core;
using Serilog.Events;

namespace PaymentAgent.Observability;

public static class ServiceLogging
{
    public static LoggerConfiguration Configure(LoggerConfiguration logger, string serviceName, string environmentName)
    {
        var informationalVersion = Assembly.GetEntryAssembly()?
            .GetCustomAttribute<AssemblyInformationalVersionAttribute>()?.InformationalVersion ?? "unknown";
        var buildMetadata = informationalVersion.IndexOf('+');
        var serviceVersion = buildMetadata < 0 ? informationalVersion : informationalVersion[..buildMetadata];
        var sourceRevision = buildMetadata < 0 ? null : informationalVersion[(buildMetadata + 1)..];
        var formatter = new EcsTextFormatter(new EcsTextFormatterConfiguration
        {
            IncludeUser = false,
            IncludeActivityData = false,
            IncludeProcess = false,
            LogEventPropertiesToFilter = new HashSet<string> { "EventUid" },
            MapCustom = (document, logEvent) =>
            {
                document.Event ??= new Elastic.CommonSchema.Event();
                document.Timestamp = logEvent.Timestamp.ToUniversalTime();
                document.Event.Created = logEvent.Timestamp.ToUniversalTime();
                document.Event.Timezone = "UTC";
                document.Event.Id = (logEvent.Properties["EventUid"] as ScalarValue)?.Value as string;
                return document;
            }
        });

        var configuration = logger
            .MinimumLevel.Information()
            .MinimumLevel.Override("Microsoft", LogEventLevel.Warning)
            .MinimumLevel.Override("System", LogEventLevel.Warning)
            .Enrich.FromLogContext()
            .Enrich.WithMachineName()
            .Enrich.WithProcessId()
            .Enrich.WithProcessName()
            .Enrich.WithThreadId()
            .Enrich.WithThreadName()
            .Enrich.With<EventContextEnricher>()
            .Enrich.WithProperty(LogTemplateProperties.ServiceName, serviceName)
            .Enrich.WithProperty(LogTemplateProperties.ServiceType, "dotnet")
            .Enrich.WithProperty(LogTemplateProperties.ServiceEnvironment, environmentName)
            .Enrich.WithProperty(LogTemplateProperties.ServiceNodeName, Environment.MachineName)
            .Enrich.WithProperty(LogTemplateProperties.ServiceVersion, serviceVersion)
            .Enrich.WithProperty(LogTemplateProperties.EventDataset, "paymentagent.application");
        if (!string.IsNullOrEmpty(sourceRevision))
        {
            configuration.Enrich.WithProperty("ServiceRevision", sourceRevision);
        }

        return configuration.WriteTo.Async(sink => sink.Console(formatter), bufferSize: 10000, blockWhenFull: true);
    }
}

internal sealed class EventContextEnricher : ILogEventEnricher
{
    public void Enrich(LogEvent logEvent, ILogEventPropertyFactory propertyFactory)
    {
        logEvent.AddPropertyIfAbsent(propertyFactory.CreateProperty("EventUid", Guid.NewGuid().ToString("N")));
        logEvent.AddPropertyIfAbsent(propertyFactory.CreateProperty(LogTemplateProperties.ProcessThreadId,
            Environment.CurrentManagedThreadId));
        if (Thread.CurrentThread.Name is { } threadName)
        {
            logEvent.AddPropertyIfAbsent(propertyFactory.CreateProperty(LogTemplateProperties.ProcessThreadName, threadName));
        }

        if (Activity.Current is { } activity)
        {
            logEvent.AddPropertyIfAbsent(propertyFactory.CreateProperty(LogTemplateProperties.TraceId,
                activity.TraceId.ToHexString()));
            logEvent.AddPropertyIfAbsent(propertyFactory.CreateProperty(LogTemplateProperties.SpanId,
                activity.SpanId.ToHexString()));
        }
    }
}
