package lens;

import java.time.Instant;
import java.util.*;
import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.web.bind.annotation.*;

@SpringBootApplication
@RestController
public class Simulator {
    public static void main(String[] args) {
        SpringApplication.run(Simulator.class, args);
    }

    enum Fault { pool, upstream, rollout, memory, ambiguous, healthy, partial, conflict }
    record Sample(String id, Instant at, String signal, int value) {}
    record Snapshot(List<Sample> logs, List<Sample> metrics, List<Sample> deployments) {}

    @GetMapping("/snapshot")
    Snapshot sample(@RequestParam Fault fault, @RequestParam int seed) {
        Random rng = new Random(seed);
        Instant now = Instant.now();
        boolean outage = fault != Fault.healthy;
        boolean released = fault == Fault.rollout || rng.nextBoolean();
        var logs = new ArrayList<Sample>();
        var metrics = new ArrayList<Sample>();
        var deploy = new ArrayList<Sample>();
        if (released) {
            deploy.add(new Sample("D1", now.minusSeconds(60 + rng.nextInt(200)), "release", 100 + rng.nextInt(900)));
        }
        logs.add(new Sample("L1", now.minusSeconds(600), "health_ok", 1));
        metrics.add(new Sample("M1", now.minusSeconds(600), "error_pct", 0));
        metrics.add(new Sample("M2", now, "error_pct", outage ? 10 + rng.nextInt(80) : 0));
        String error = switch(fault) {
            case pool, partial, conflict -> "connection_wait_timeout";
            case upstream -> "gateway_timeout";
            case rollout -> "invalid_config";
            case memory -> "gc_stall";
            default -> outage ? "request_failed" : "health_ok";
        };
        logs.add(new Sample("L2", now.minusSeconds(25), error, 1 + rng.nextInt(30)));
        int high = 95 + rng.nextInt(6);
        metrics.add(new Sample("M3", now, "pool_pct", fault == Fault.pool ? high : rng.nextInt(65)));
        metrics.add(new Sample("M4", now, "heap_pct", fault == Fault.memory || fault == Fault.conflict ? high : rng.nextInt(70)));
        metrics.add(new Sample("M5", now, "dependency_ms", fault == Fault.upstream ? 2000 + rng.nextInt(5000) : rng.nextInt(200)));
        if (fault == Fault.partial) metrics.clear();
        Collections.shuffle(metrics, rng);
        return new Snapshot(logs, metrics, deploy);
    }
}
