WHAT TO LABEL
Every use of the database through Entity Framework Core in the files listed under THE FILES, and in no other file. You may read other files to understand these. Many of the files have no use at all; that is expected.

KINDS
- "access": a place that names a set of a database context, or that hands an entity to the context.
  * A set is named by its property (`db.Users`, `_context.Orders`), by `Set<T>()`, or by a field, property or parameter that holds a set (`_dbSet.Add(x)`). The place is where the name of the set (or `Set`) stands. The rest of the chain (`.Where(...).ToListAsync()`) belongs to the same use.
  * An entity is handed to the context by `db.Add(x)`, `db.Update(x)`, `db.Remove(x)`, `db.Attach(x)`, `db.AddRange(...)`, `db.Entry(x)`, `db.Find<T>(...)`. The place is where the name of that method stands.
  * One label for each time a set is named: a query that joins two sets has two. On one line, uses with the same operation and the same entity are one label.
  * Not a use: code that only keeps the set in a field or property (`_dbSet = context.Set<T>();`), Include and ThenInclude, a navigation property (`user.Orders`), a query that is already in a variable, the configuration in OnModelCreating, UserManager, RoleManager and SignInManager.
- "generic": a call, from outside, of a method of a GENERIC class or interface of the project (such as `_users.GetByIdAsync(id)`, where `_users` is an IRepository<User>), when that method uses a set of its type parameter. The place is where the name of the called method stands. Also when the class of the object is not generic itself but inherits the method from a generic class (`UserRepository : Repository<User>`).
- "declare": the declaration of a set in a context (`public DbSet<User> Users`).
- "save": a call of SaveChanges or SaveChangesAsync of the context.
- "sql": SQL given to the database directly (`db.Database.ExecuteSqlRaw(...)`, `db.Database.SqlQuery...`). FromSql on a set is an "access".

FIELDS
- "file": relative to the root of the repository, with "/".
- "line": the line of the place as said above. "quote": a piece of that line, word for word, at least 6 characters.
- "operation", for "access" and "generic", else null:
  * "write" when the chain adds, updates or attaches (Add, AddAsync, AddRange, Update, UpdateRange, Attach, ExecuteUpdate; `Entry(x).State = EntityState.Modified`);
  * "delete" when it removes (Remove, RemoveRange, ExecuteDelete; `Entry(x).State = EntityState.Deleted`);
  * "read" for everything else, also when what was read is changed later.
  * For "generic" it is what the called method does with the set; when it does several things, the strongest: delete, then write, then read.
- "entity", for "access", "generic" and "declare", else null: the class of what is stored, without its namespace: "User". For a set that is inherited from a library class (`Users` of an IdentityDbContext<AppUser>) the class that is stored. In a generic class, when the entity is the type parameter, null. For "generic" the type argument that holds at the call.
- "collection": the name of the set as written ("Users"); null for `Set<T>()`, for a field that holds a set and for an entity handed to the context.
