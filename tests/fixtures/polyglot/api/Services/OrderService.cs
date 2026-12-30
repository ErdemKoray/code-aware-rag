namespace Shop.Services
{
    public record Order(int Id, decimal Total);

    public enum OrderState
    {
        Open,
        Paid,
    }

    public interface IOrderService
    {
        Order? Load(int id);
        Order Save(Order order);
    }

    public class OrderService : IOrderService
    {
        private readonly Dictionary<int, Order> _all = new();

        public Order? Load(int id) => _all.GetValueOrDefault(id);

        public Order Save(Order order)
        {
            Check(order);
            _all[order.Id] = order;
            return order;
        }

        private static void Check(Order order)
        {
            if (order.Total < 0)
            {
                throw new ArgumentException("negative total");
            }
        }
    }

    public struct Money
    {
        public decimal Amount;
    }
}
