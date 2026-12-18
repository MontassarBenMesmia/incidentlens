FROM eclipse-temurin:17-jre-alpine
COPY simulator/target/simulator.jar /app.jar
USER 10001
ENTRYPOINT ["java","-Xmx160m","-jar","/app.jar"]
