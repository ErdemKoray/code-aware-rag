using Shop.Services;

var builder = WebApplication.CreateBuilder(args);
builder.Services.AddScoped<IOrderService, OrderService>();

var app = builder.Build();
app.MapGet("/health", () => Results.Ok());
app.Run();
