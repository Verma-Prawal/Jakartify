# Inventory service: HttpServlet, raw JDBC with DriverManager, Calendar, javax.servlet

Servlet-era service with hand-written JDBC. Rules move javax.servlet to jakarta.servlet; the LLM
converts the servlet to a @RestController and the repository to JdbcTemplate.
