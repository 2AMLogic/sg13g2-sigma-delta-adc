// Activity capture for the routed sinc3_decimator (flow/run.py).
//
// Applies one modulator bit per clock from +bits (one 0/1 per line), writes
// every output word to +words, and records the nets of the netlist in +vcd
// over WINDOW clocks, after SETTLE clocks that flush the reset history. The
// window opens and closes on a falling clock edge. Any unknown output word
// or a wrong word count prints FAIL.
`timescale 1ns/1ps
module power_bench;
    parameter integer SETTLE = 2048;
    parameter integer WINDOW = 8192;       // two periods of 1 kHz
    localparam real    HALF  = 122.0703125; // 4.096 MHz

    reg clk = 1'b0, rst = 1'b1, din = 1'b0, din_valid = 1'b0;
    wire signed [15:0] dout;
    wire dout_valid;
    reg bits [0:SETTLE+WINDOW-1];
    reg [2047:0] bits_path, words_path, vcd_path;
    integer n, fd, words = 0, unknown = 0;

    sinc3_decimator dut (.clk(clk), .rst(rst), .din(din),
                         .din_valid(din_valid), .dout(dout), .dout_valid(dout_valid));

    always #HALF clk = ~clk;

    // Sampled mid-cycle, after the routed clock-to-output delay.
    always @(negedge clk) if (!rst) begin
        if (dout_valid === 1'b1) begin
            words = words + 1;
            if (^dout === 1'bx) unknown = unknown + 1;
            $fdisplay(fd, "%0d", dout);
        end else if (dout_valid !== 1'b0) unknown = unknown + 1;
    end

    initial begin
        if (!$value$plusargs("bits=%s", bits_path) ||
            !$value$plusargs("words=%s", words_path) ||
            !$value$plusargs("vcd=%s", vcd_path)) begin
            $display("FAIL: missing plusarg");
            $finish;
        end
        $readmemb(bits_path, bits);
        fd = $fopen(words_path, "w");
        repeat (3) @(negedge clk);
        for (n = 0; n < SETTLE + WINDOW; n = n + 1) begin
            rst = 1'b0;
            din = bits[n];
            din_valid = 1'b1;
            if (n == SETTLE) begin
                $dumpfile(vcd_path);
                $dumpvars(1, dut);
            end
            @(negedge clk);
        end
        $dumpoff;
        #1;
        $fclose(fd);
        if (unknown == 0 && words == (SETTLE + WINDOW) / 128) $display("PASS");
        else $display("FAIL: %0d words, %0d unknown", words, unknown);
        $finish;
    end
endmodule
