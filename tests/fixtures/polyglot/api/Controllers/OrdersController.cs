using Microsoft.AspNetCore.Mvc;
using Shop.Services;

namespace Shop.Controllers;

/// <summary>Orders over HTTP.</summary>
[ApiController]
[Route("api/[controller]")]
public class OrdersController : ControllerBase
{
    private readonly IOrderService _orders;

    public OrdersController(IOrderService orders)
    {
        _orders = orders;
    }

    // One order, or 404.
    [HttpGet("{id:int}")]
    public ActionResult<Order> Find(int id)
    {
        var order = _orders.Load(id);
        return order is null ? NotFound() : Ok(order);
    }

    [HttpPost]
    public ActionResult<Order> Create(Order order) => Ok(_orders.Save(order));

    public string Label { get; set; } = "orders";
}
